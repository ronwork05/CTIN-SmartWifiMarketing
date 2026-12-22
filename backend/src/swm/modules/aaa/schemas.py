"""Pydantic DTOs, FreeRADIUS normalization, and observation-state classifiers for AAA."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from copy import deepcopy
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from swm.core.crypto import hash_mac, normalize_mac
from swm.core.time import ensure_utc, parse_iso_utc
from swm.db.enums import (
    AccountingEventType,
    AccountingMatchStatus,
    AnalyticsEventType,
    SessionLifecycleState,
    SessionObservationState,
    SourceChannel,
)

__all__ = [
    "AccountingEventInput",
    "AccountingEventRecord",
    "AccountingHandleResult",
    "AuthDecisionInput",
    "AuthDecisionResult",
    "AuthDecisionType",
    "NetworkSessionRecord",
    "ObservationSweepResult",
    "ObservationThresholds",
    "SessionReconciliationRecord",
    "classify_observation_state",
    "extract_called_station_mac",
    "get_freeradius_attr",
    "normalize_accounting_event_type",
]

_GIGAWORD_MULTIPLIER = 2**32
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_RAW_MAC_RE = re.compile(
    r"(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}"
    r"|(?:[0-9a-fA-F]{4}\.){2}[0-9a-fA-F]{4}"
    r"|(?<![0-9a-fA-F])[0-9a-fA-F]{12}(?![0-9a-fA-F])"
)

_EVENT_TYPE_ALIASES: dict[str, AccountingEventType] = {
    "start": AccountingEventType.START,
    "interim": AccountingEventType.INTERIM,
    "interim-update": AccountingEventType.INTERIM,
    "interim_update": AccountingEventType.INTERIM,
    "alive": AccountingEventType.INTERIM,
    "stop": AccountingEventType.STOP,
}


def _strip_required_str(value: str, field_name: str, *, max_len: int | None = None) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must not be blank.")
    if max_len is not None and len(stripped) > max_len:
        raise ValueError(f"{field_name} must be at most {max_len} characters.")
    return stripped


def _strip_optional_str(
    value: str | None, field_name: str, *, max_len: int | None = None
) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if max_len is not None and len(stripped) > max_len:
        raise ValueError(f"{field_name} must be at most {max_len} characters.")
    return stripped


def _reject_raw_mac(value: str | None) -> str | None:
    if value is None:
        return None
    without_uuids = _UUID_RE.sub("", value)
    if _RAW_MAC_RE.search(without_uuids):
        raise ValueError("Raw MAC address is not allowed; provide a hashed MAC value.")
    return value


def _parse_required_utc(value: datetime | str) -> datetime:
    if isinstance(value, str):
        return parse_iso_utc(value)
    return ensure_utc(value)


def _parse_optional_utc(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    return _parse_required_utc(value)


def _parse_non_negative_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a non-negative integer.")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError(f"{field_name} must not be blank.")
        parsed = int(stripped)
    else:
        raise ValueError(f"{field_name} must be a non-negative integer.")
    if parsed < 0:
        raise ValueError(f"{field_name} must be non-negative.")
    return parsed


def _parse_optional_non_negative_int(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return _parse_non_negative_int(value, field_name)


def _unwrap_freeradius_value(raw: Any) -> Any:
    """Unwrap FreeRADIUS rlm_rest JSON ``{"type": ..., "value": [...]}`` or flat values."""
    if isinstance(raw, Mapping) and "value" in raw:
        inner = raw["value"]
        if isinstance(inner, list | tuple):
            return inner[0] if inner else None
        return inner
    if isinstance(raw, list | tuple):
        return raw[0] if raw else None
    return raw


def get_freeradius_attr(payload: Mapping[str, Any], *keys: str) -> Any:
    """Return the first non-None unwrapped attribute value (preserving numeric 0)."""
    for key in keys:
        if key in payload:
            val = _unwrap_freeradius_value(payload[key])
            if val is not None:
                return val
    return None


_get_freeradius_attr = get_freeradius_attr


def _parse_freeradius_timestamp(raw: Any, fallback: datetime | None) -> datetime:
    unwrapped = _unwrap_freeradius_value(raw)
    if unwrapped is None or (isinstance(unwrapped, str) and not unwrapped.strip()):
        if fallback is None:
            raise ValueError("Event-Timestamp is missing and no fallback timestamp was provided.")
        return ensure_utc(fallback)
    if isinstance(unwrapped, datetime):
        return ensure_utc(unwrapped)
    if isinstance(unwrapped, int | float) and not isinstance(unwrapped, bool):
        return datetime.fromtimestamp(float(unwrapped), tz=UTC)
    if isinstance(unwrapped, str):
        stripped = unwrapped.strip()
        if stripped.isdigit():
            return datetime.fromtimestamp(int(stripped), tz=UTC)
        normalized_ws = " ".join(stripped.split())
        for fmt in ("%b %d %Y %H:%M:%S UTC", "%b %d %Y %H:%M:%S GMT"):
            try:
                return datetime.strptime(normalized_ws, fmt).replace(tzinfo=UTC)
            except ValueError:
                pass
        try:
            return ensure_utc(datetime.strptime(normalized_ws, "%b %d %Y %H:%M:%S %z"))
        except ValueError:
            pass
        try:
            parsed_rfc = parsedate_to_datetime(stripped)
        except (TypeError, ValueError):
            parsed_rfc = None
        if parsed_rfc is not None:
            if parsed_rfc.tzinfo is None:
                raise ValueError("Naive FreeRADIUS timestamp without timezone is forbidden.")
            return ensure_utc(parsed_rfc)
        return parse_iso_utc(stripped)
    raise ValueError("Unsupported Event-Timestamp format.")


def extract_called_station_mac(raw_called: str) -> str:
    """Extract MAC portion from Called-Station-Id (handles '<mac>:<ssid>' or bare MAC)."""
    candidate = raw_called.strip()
    if not candidate:
        raise ValueError("Called-Station-Id is blank.")
    # Colon-separated MAC with trailing ':SSID' (e.g. 'AA:BB:CC:DD:EE:FF:MySSID' or hyphenated).
    for sep in (":", "-"):
        parts = candidate.split(sep)
        if len(parts) > 6 and all(len(part) == 2 for part in parts[:6]):
            return normalize_mac(sep.join(parts[:6]))
    # Bare 12-hex or dot-separated MAC with trailing ':SSID'.
    if ":" in candidate:
        prefix, _ = candidate.split(":", 1)
        try:
            return normalize_mac(prefix)
        except ValueError:
            pass
    return normalize_mac(candidate)


_extract_called_station_mac = extract_called_station_mac


def normalize_accounting_event_type(value: AccountingEventType | str) -> AccountingEventType:
    """Normalize RADIUS/internal accounting status strings into ``AccountingEventType``."""
    if isinstance(value, AccountingEventType):
        return value
    if not isinstance(value, str):
        raise ValueError("event_type must be a string or AccountingEventType.")
    normalized = value.strip().lower()
    mapped = _EVENT_TYPE_ALIASES.get(normalized)
    if mapped is None:
        raise ValueError(f"Unsupported accounting event type: {value!r}")
    return mapped


class AuthDecisionType(StrEnum):
    """RADIUS authentication outcomes observed on the control/AAA boundary."""

    ACCESS_ACCEPT = "ACCESS_ACCEPT"
    ACCESS_REJECT = "ACCESS_REJECT"


class AccountingEventInput(BaseModel):
    """Normalized RADIUS Accounting input for ``AccountingIngest.handle()``."""

    model_config = ConfigDict(frozen=True)

    tenant_id: UUID
    source_event_id: str = Field(..., min_length=1, max_length=160)
    event_type: AccountingEventType
    occurred_at: datetime
    acct_session_id: str | None = Field(default=None, max_length=128)
    acct_unique_id: str | None = Field(default=None, max_length=128)
    attempt_id: UUID | None = None
    correlation_key: str | None = Field(default=None, max_length=255)
    client_mac_hash: str | None = Field(default=None, max_length=160)
    ap_mac_hash: str | None = Field(default=None, max_length=160)
    bytes_in: int = Field(default=0, ge=0)
    bytes_out: int = Field(default=0, ge=0)
    packets_in: int | None = Field(default=None, ge=0)
    packets_out: int | None = Field(default=None, ge=0)
    session_time_s: int | None = Field(default=None, ge=0)
    terminate_cause: str | None = Field(default=None, max_length=64)

    @field_validator("source_event_id")
    @classmethod
    def _validate_source_event_id(cls, value: str) -> str:
        return _strip_required_str(value, "source_event_id", max_len=160)

    @field_validator("event_type", mode="before")
    @classmethod
    def _validate_event_type(cls, value: AccountingEventType | str) -> AccountingEventType:
        return normalize_accounting_event_type(value)

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _validate_occurred_at(cls, value: datetime | str) -> datetime:
        return _parse_required_utc(value)

    @field_validator("acct_session_id", "acct_unique_id")
    @classmethod
    def _validate_session_ids(cls, value: str | None) -> str | None:
        return _strip_optional_str(value, "session_id", max_len=128)

    @field_validator("correlation_key")
    @classmethod
    def _validate_correlation_key(cls, value: str | None) -> str | None:
        return _strip_optional_str(value, "correlation_key", max_len=255)

    @field_validator("client_mac_hash", "ap_mac_hash")
    @classmethod
    def _validate_mac_hash(cls, value: str | None) -> str | None:
        stripped = _strip_optional_str(value, "mac_hash", max_len=160)
        return _reject_raw_mac(stripped)

    @field_validator("terminate_cause")
    @classmethod
    def _validate_terminate_cause(cls, value: str | None) -> str | None:
        return _strip_optional_str(value, "terminate_cause", max_len=64)

    @classmethod
    def from_freeradius_payload(
        cls,
        payload: Mapping[str, Any],
        *,
        tenant_id: UUID,
        mac_hash_salt: str | bytes,
        mac_hash_key_version: str = "v1",
        received_at: datetime | None = None,
    ) -> AccountingEventInput:
        """Build a sanitized ``AccountingEventInput`` from a FreeRADIUS rlm_rest JSON payload.

        Raw MACs (``Calling-Station-Id`` / ``Called-Station-Id``) are hashed in memory and raw
        IP attributes (``Framed-IP-Address``, ``NAS-IP-Address``) are ignored (INV-4).
        """
        raw_status = _get_freeradius_attr(payload, "Acct-Status-Type", "event_type")
        if raw_status is None:
            raise ValueError("Missing Acct-Status-Type in FreeRADIUS accounting payload.")
        event_type = normalize_accounting_event_type(str(raw_status))

        raw_ts = _get_freeradius_attr(payload, "Event-Timestamp", "occurred_at")
        has_explicit_ts = raw_ts is not None and not (
            isinstance(raw_ts, str) and not raw_ts.strip()
        )
        occurred_at = _parse_freeradius_timestamp(
            raw_ts,
            fallback=received_at,
        )

        raw_acct_session_id = _get_freeradius_attr(payload, "Acct-Session-Id")
        acct_session_id = _strip_optional_str(
            str(raw_acct_session_id) if raw_acct_session_id is not None else None,
            "Acct-Session-Id",
            max_len=128,
        )
        raw_acct_unique_id = _get_freeradius_attr(payload, "Acct-Unique-Session-Id")
        acct_unique_id = _strip_optional_str(
            str(raw_acct_unique_id) if raw_acct_unique_id is not None else None,
            "Acct-Unique-Session-Id",
            max_len=128,
        )

        attempt_id: UUID | None = None
        raw_user = _get_freeradius_attr(payload, "User-Name", "attempt_id")
        if raw_user is not None and str(raw_user).strip():
            try:
                attempt_id = UUID(str(raw_user).strip())
            except ValueError:
                attempt_id = None

        raw_corr = _get_freeradius_attr(payload, "Correlation-Key", "correlation_key")
        correlation_key = _strip_optional_str(
            str(raw_corr) if raw_corr is not None else None,
            "correlation_key",
            max_len=255,
        )

        client_mac_hash: str | None = None
        raw_calling = _get_freeradius_attr(payload, "Calling-Station-Id")
        if raw_calling is not None and str(raw_calling).strip():
            client_mac_hash = hash_mac(
                str(raw_calling),
                mac_hash_salt,
                key_version=mac_hash_key_version,
            )

        ap_mac_hash: str | None = None
        raw_called = _get_freeradius_attr(payload, "Called-Station-Id")
        if raw_called is not None and str(raw_called).strip():
            ap_mac = _extract_called_station_mac(str(raw_called))
            ap_mac_hash = hash_mac(
                ap_mac,
                mac_hash_salt,
                key_version=mac_hash_key_version,
            )

        in_octets = _parse_optional_non_negative_int(
            _get_freeradius_attr(payload, "Acct-Input-Octets"), "Acct-Input-Octets"
        )
        in_giga = _parse_optional_non_negative_int(
            _get_freeradius_attr(payload, "Acct-Input-Gigawords"), "Acct-Input-Gigawords"
        )
        out_octets = _parse_optional_non_negative_int(
            _get_freeradius_attr(payload, "Acct-Output-Octets"), "Acct-Output-Octets"
        )
        out_giga = _parse_optional_non_negative_int(
            _get_freeradius_attr(payload, "Acct-Output-Gigawords"), "Acct-Output-Gigawords"
        )
        bytes_in = (in_giga or 0) * _GIGAWORD_MULTIPLIER + (in_octets or 0)
        bytes_out = (out_giga or 0) * _GIGAWORD_MULTIPLIER + (out_octets or 0)

        packets_in = _parse_optional_non_negative_int(
            _get_freeradius_attr(payload, "Acct-Input-Packets"), "Acct-Input-Packets"
        )
        packets_out = _parse_optional_non_negative_int(
            _get_freeradius_attr(payload, "Acct-Output-Packets"), "Acct-Output-Packets"
        )
        session_time_s = _parse_optional_non_negative_int(
            _get_freeradius_attr(payload, "Acct-Session-Time"), "Acct-Session-Time"
        )
        raw_terminate = _get_freeradius_attr(payload, "Acct-Terminate-Cause")
        terminate_cause = _strip_optional_str(
            str(raw_terminate) if raw_terminate is not None else None,
            "Acct-Terminate-Cause",
            max_len=64,
        )

        raw_source_event_id = _get_freeradius_attr(payload, "source_event_id")
        if raw_source_event_id is not None and str(raw_source_event_id).strip():
            source_event_id = _strip_required_str(
                str(raw_source_event_id), "source_event_id", max_len=160
            )
        else:
            key_base = (
                acct_unique_id
                or acct_session_id
                or (str(attempt_id) if attempt_id is not None else None)
                or correlation_key
                or client_mac_hash
                or "anon"
            )
            ts_part = str(int(occurred_at.timestamp())) if has_explicit_ts else "no_ts"
            raw_derived = (
                f"{key_base}:{event_type.value}:{ts_part}:"
                f"{session_time_s or 0}:{bytes_in}:{bytes_out}"
            )
            if len(raw_derived) <= 160:
                source_event_id = raw_derived
            else:
                digest = hashlib.sha256(raw_derived.encode("utf-8")).hexdigest()
                source_event_id = f"sha256:{digest}:{event_type.value}"[:160]

        return cls(
            tenant_id=tenant_id,
            source_event_id=source_event_id,
            event_type=event_type,
            occurred_at=occurred_at,
            acct_session_id=acct_session_id,
            acct_unique_id=acct_unique_id,
            attempt_id=attempt_id,
            correlation_key=correlation_key,
            client_mac_hash=client_mac_hash,
            ap_mac_hash=ap_mac_hash,
            bytes_in=bytes_in,
            bytes_out=bytes_out,
            packets_in=packets_in,
            packets_out=packets_out,
            session_time_s=session_time_s,
            terminate_cause=terminate_cause,
        )


class AuthDecisionInput(BaseModel):
    """RADIUS Access-Accept / Access-Reject notification for an attempt."""

    model_config = ConfigDict(frozen=True)

    tenant_id: UUID
    attempt_id: UUID
    decision: AuthDecisionType
    occurred_at: datetime
    reason: str | None = Field(default=None, max_length=64)

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _validate_occurred_at(cls, value: datetime | str) -> datetime:
        return _parse_required_utc(value)

    @field_validator("reason")
    @classmethod
    def _validate_reason(cls, value: str | None) -> str | None:
        return _strip_optional_str(value, "reason", max_len=64)


class AccountingEventRecord(BaseModel):
    """Persisted representation matching the 9 columns of ``accounting_events``."""

    model_config = ConfigDict(frozen=True)

    acct_event_id: UUID
    tenant_id: UUID
    session_id: UUID | None = None
    source_event_id: str = Field(..., min_length=1, max_length=160)
    type: AccountingEventType
    occurred_at: datetime
    received_at: datetime
    counters: dict[str, Any] = Field(default_factory=dict)
    match_status: AccountingMatchStatus

    @field_validator("occurred_at", "received_at", mode="before")
    @classmethod
    def _validate_timestamps(cls, value: datetime | str) -> datetime:
        return _parse_required_utc(value)

    @field_validator("counters", mode="before")
    @classmethod
    def _copy_counters(cls, value: Any) -> dict[str, Any]:
        if value is None:
            return {}
        if not isinstance(value, Mapping):
            raise ValueError("counters must be a mapping.")
        return {str(k): deepcopy(v) for k, v in value.items()}

    @model_validator(mode="after")
    def _validate_matched_requires_session(self) -> AccountingEventRecord:
        if self.match_status == AccountingMatchStatus.MATCHED and self.session_id is None:
            raise ValueError("MATCHED accounting event requires session_id.")
        return self


class NetworkSessionRecord(BaseModel):
    """Persisted representation matching ``network_sessions``."""

    model_config = ConfigDict(frozen=True)

    session_id: UUID
    tenant_id: UUID
    attempt_id: UUID
    ap_id: UUID
    external_session_id: str | None = None
    lifecycle_state: SessionLifecycleState
    observation_state: SessionObservationState
    started_at: datetime | None = None
    ended_at: datetime | None = None
    last_observed_at: datetime | None = None
    end_reason: str | None = None
    bytes_in: int = Field(default=0, ge=0)
    bytes_out: int = Field(default=0, ge=0)
    location_snapshot: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    row_version: int = Field(default=1, ge=1)

    @field_validator("started_at", "ended_at", "last_observed_at", mode="before")
    @classmethod
    def _validate_optional_timestamps(cls, value: datetime | str | None) -> datetime | None:
        return _parse_optional_utc(value)

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _validate_required_timestamps(cls, value: datetime | str) -> datetime:
        return _parse_required_utc(value)

    @field_validator("location_snapshot", mode="before")
    @classmethod
    def _copy_location_snapshot(cls, value: Any) -> dict[str, Any]:
        if value is None:
            return {}
        if not isinstance(value, Mapping):
            raise ValueError("location_snapshot must be a mapping.")
        return {str(k): deepcopy(v) for k, v in value.items()}

    @model_validator(mode="after")
    def _validate_lifecycle_invariants(self) -> NetworkSessionRecord:
        if self.lifecycle_state == SessionLifecycleState.PENDING and (
            self.started_at is not None or self.ended_at is not None
        ):
            raise ValueError("PENDING session must not have started_at or ended_at.")
        if self.lifecycle_state == SessionLifecycleState.ACTIVE and (
            self.started_at is None or self.ended_at is not None
        ):
            raise ValueError("ACTIVE session requires started_at and must not have ended_at.")
        if self.lifecycle_state == SessionLifecycleState.ENDED:
            if self.started_at is None or self.ended_at is None:
                raise ValueError("ENDED session requires both started_at and ended_at.")
            if self.ended_at < self.started_at:
                raise ValueError("ENDED session ended_at must be >= started_at.")
        if self.lifecycle_state == SessionLifecycleState.FAILED and self.started_at is not None:
            raise ValueError("FAILED session must never have started_at.")
        return self


class SessionReconciliationRecord(BaseModel):
    """Session joined with server-side attempt/AP reconciliation metadata."""

    model_config = ConfigDict(frozen=True)

    session: NetworkSessionRecord
    location_id: UUID | None = None
    campaign_revision_id: UUID | None = None
    source_channel: SourceChannel = SourceChannel.WIFI
    correlation_id: str | None = None
    correlation_key: str | None = None
    client_mac_hash: str | None = None
    ap_mac_hash: str | None = None

    @field_validator("client_mac_hash", "ap_mac_hash")
    @classmethod
    def _validate_mac_hash(cls, value: str | None) -> str | None:
        return _reject_raw_mac(value)


class ObservationThresholds(BaseModel):
    """Age thresholds for classifying ``observation_state`` (FRESH -> STALE -> UNKNOWN)."""

    model_config = ConfigDict(frozen=True)

    stale_after_seconds: int = Field(default=300, gt=0)
    unknown_after_seconds: int = Field(default=900, gt=0)

    @model_validator(mode="after")
    def _validate_order(self) -> ObservationThresholds:
        if self.stale_after_seconds >= self.unknown_after_seconds:
            raise ValueError(
                "stale_after_seconds must be strictly less than unknown_after_seconds."
            )
        return self


def classify_observation_state(
    session: NetworkSessionRecord,
    *,
    now: datetime,
    thresholds: ObservationThresholds | None = None,
) -> SessionObservationState:
    """Classify ``observation_state`` without ever mutating ``lifecycle_state`` (SDD §2.2)."""
    effective = thresholds or ObservationThresholds()
    utc_now_dt = ensure_utc(now)

    if session.lifecycle_state in (
        SessionLifecycleState.ENDED,
        SessionLifecycleState.FAILED,
    ):
        return session.observation_state

    if session.lifecycle_state == SessionLifecycleState.PENDING:
        return SessionObservationState.UNKNOWN

    reference = session.last_observed_at or session.started_at
    if reference is None:
        return SessionObservationState.UNKNOWN

    age_seconds = (utc_now_dt - ensure_utc(reference)).total_seconds()
    if age_seconds < effective.stale_after_seconds:
        return SessionObservationState.FRESH
    if age_seconds < effective.unknown_after_seconds:
        return SessionObservationState.STALE
    return SessionObservationState.UNKNOWN


class AccountingHandleResult(BaseModel):
    """Result returned by ``AccountingIngest.handle()``."""

    model_config = ConfigDict(frozen=True)

    accounting_event: AccountingEventRecord
    session: NetworkSessionRecord | None = None
    deduplicated: bool
    session_updated: bool
    analytics_emitted: tuple[AnalyticsEventType, ...] = ()
    quarantine_reason: str | None = None


class AuthDecisionResult(BaseModel):
    """Result returned by ``AccountingIngest.handle_auth_decision()``."""

    model_config = ConfigDict(frozen=True)

    session: NetworkSessionRecord | None = None
    session_updated: bool
    lifecycle_state: SessionLifecycleState | None = None


class ObservationSweepResult(BaseModel):
    """Summary returned by ``AccountingIngest.reconcile_observation_states()``."""

    model_config = ConfigDict(frozen=True)

    checked_count: int = Field(ge=0)
    updated_count: int = Field(ge=0)
    stale_count: int = Field(ge=0)
    unknown_count: int = Field(ge=0)
    updated_session_ids: tuple[UUID, ...] = ()
