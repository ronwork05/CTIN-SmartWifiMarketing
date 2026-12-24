"""Immutable Pydantic v2 DTOs for the delivery module (SDD §2.1–2.2; INV-1, INV-2, INV-4)."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from swm.adapters.base import DeclineAction, GrantAction
from swm.core.time import ensure_utc
from swm.db.enums import (
    PortalAttemptStatus,
    SessionLifecycleState,
    SessionObservationState,
    SourceChannel,
)


def _ensure_utc_required(value: datetime) -> datetime:
    return ensure_utc(value)


def _ensure_utc_optional(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return ensure_utc(value)


def _copy_json_object(value: Any, field_name: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError(f"{field_name} must be a JSON object mapping.")
    return {str(k): deepcopy(v) for k, v in value.items()}


class PortalDecisionChoice(StrEnum):
    """User decision submitted on the captive portal."""

    ACCEPT = "ACCEPT"
    DECLINE = "DECLINE"


class PortalAttemptRecord(BaseModel):
    """Canonical projection matching ``portal_attempts`` (15 columns)."""

    model_config = ConfigDict(frozen=True)

    attempt_id: UUID
    tenant_id: UUID
    ap_id: UUID
    campaign_revision_id: UUID
    token_hash: str = Field(..., min_length=1, max_length=128)
    status: PortalAttemptStatus
    client_mac_hash: str = Field(..., min_length=1, max_length=160)
    client_ip_hash: str | None = Field(default=None, max_length=160)
    entry_vendor_context_redacted: dict[str, Any] = Field(default_factory=dict)
    expires_at: datetime
    correlation_id: str = Field(..., min_length=1, max_length=128)
    source_channel: SourceChannel = SourceChannel.WIFI
    created_at: datetime
    consented_at: datetime | None = None
    grant_initiated_at: datetime | None = None

    @field_validator("expires_at", "created_at")
    @classmethod
    def _validate_required_utc(cls, value: datetime) -> datetime:
        return _ensure_utc_required(value)

    @field_validator("consented_at", "grant_initiated_at")
    @classmethod
    def _validate_optional_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc_optional(value)

    @field_validator("entry_vendor_context_redacted", mode="before")
    @classmethod
    def _validate_vendor_context(cls, value: Any) -> dict[str, Any]:
        return _copy_json_object(value, "entry_vendor_context_redacted")

    @model_validator(mode="after")
    def _enforce_db_invariants(self) -> PortalAttemptRecord:
        if self.expires_at <= self.created_at:
            raise ValueError("expires_at must be strictly after created_at.")
        if self.consented_at is not None and self.status not in {
            PortalAttemptStatus.CONSENTED,
            PortalAttemptStatus.GRANT_INITIATED,
            PortalAttemptStatus.ERROR,
        }:
            raise ValueError(
                "consented_at is only allowed in CONSENTED, GRANT_INITIATED, or ERROR."
            )
        if self.status == PortalAttemptStatus.CONSENTED and self.consented_at is None:
            raise ValueError("CONSENTED attempt requires consented_at.")
        if (
            self.grant_initiated_at is not None
            and self.status != PortalAttemptStatus.GRANT_INITIATED
        ):
            raise ValueError("grant_initiated_at is only allowed in GRANT_INITIATED.")
        if self.status == PortalAttemptStatus.GRANT_INITIATED and (
            self.consented_at is None or self.grant_initiated_at is None
        ):
            raise ValueError(
                "GRANT_INITIATED attempt requires consented_at and grant_initiated_at."
            )
        return self


class NetworkSessionRecord(BaseModel):
    """Canonical projection matching ``network_sessions`` (17 columns)."""

    model_config = ConfigDict(frozen=True)

    session_id: UUID
    tenant_id: UUID
    attempt_id: UUID
    ap_id: UUID
    external_session_id: str | None = Field(default=None, max_length=128)
    lifecycle_state: SessionLifecycleState = SessionLifecycleState.PENDING
    observation_state: SessionObservationState = SessionObservationState.UNKNOWN
    started_at: datetime | None = None
    ended_at: datetime | None = None
    last_observed_at: datetime | None = None
    end_reason: str | None = Field(default=None, max_length=64)
    bytes_in: int = Field(default=0, ge=0)
    bytes_out: int = Field(default=0, ge=0)
    location_snapshot: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    row_version: int = Field(default=1, ge=1)

    @field_validator("created_at", "updated_at")
    @classmethod
    def _validate_required_utc(cls, value: datetime) -> datetime:
        return _ensure_utc_required(value)

    @field_validator("started_at", "ended_at", "last_observed_at")
    @classmethod
    def _validate_optional_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc_optional(value)

    @field_validator("location_snapshot", mode="before")
    @classmethod
    def _validate_location_snapshot(cls, value: Any) -> dict[str, Any]:
        return _copy_json_object(value, "location_snapshot")

    @model_validator(mode="after")
    def _enforce_db_invariants(self) -> NetworkSessionRecord:
        if self.lifecycle_state == SessionLifecycleState.PENDING and (
            self.started_at is not None or self.ended_at is not None
        ):
            raise ValueError("PENDING session must not have started_at or ended_at (INV-1).")
        if self.lifecycle_state == SessionLifecycleState.ACTIVE and (
            self.started_at is None or self.ended_at is not None
        ):
            raise ValueError("ACTIVE session must have started_at and no ended_at.")
        if self.lifecycle_state == SessionLifecycleState.ENDED:
            if self.started_at is None or self.ended_at is None:
                raise ValueError("ENDED session requires started_at and ended_at.")
            if self.ended_at < self.started_at:
                raise ValueError("ENDED session ended_at must be >= started_at.")
        if self.lifecycle_state == SessionLifecycleState.FAILED and self.started_at is not None:
            raise ValueError("FAILED session must not have started_at.")
        return self


class AtomicAttemptUpdateResult(BaseModel):
    """Result of an atomic conditional ``UPDATE portal_attempts`` operation."""

    model_config = ConfigDict(frozen=True)

    rowcount: int = Field(..., ge=0)
    attempt: PortalAttemptRecord | None = None

    @model_validator(mode="after")
    def _validate_rowcount_consistency(self) -> AtomicAttemptUpdateResult:
        if (self.rowcount == 0) != (self.attempt is None):
            raise ValueError("attempt must be None iff rowcount == 0.")
        return self


class PortalEntryResult(BaseModel):
    """Result returned by ``PortalService.enter()`` for SSR rendering."""

    model_config = ConfigDict(frozen=True)

    attempt_id: UUID
    tenant_id: UUID
    ap_id: UUID
    location_id: UUID
    campaign_id: UUID
    campaign_revision_id: UUID
    status: PortalAttemptStatus
    attempt_token: str = Field(..., min_length=1, repr=False)
    csrf_token: str = Field(..., min_length=1, repr=False)
    expires_at: datetime
    correlation_id: str
    portal_flow_config: dict[str, Any]
    policy_config: dict[str, Any]
    locale: str
    is_fallback_campaign: bool

    @field_validator("expires_at")
    @classmethod
    def _validate_expires_at(cls, value: datetime) -> datetime:
        return _ensure_utc_required(value)


class PortalDecisionInput(BaseModel):
    """Input DTO for ``PortalService.decide()``."""

    model_config = ConfigDict(frozen=True)

    attempt_id: UUID
    attempt_token: str = Field(..., min_length=1, repr=False)
    csrf_token: str = Field(..., min_length=1, repr=False)
    decision: PortalDecisionChoice
    correlation_id: str | None = None

    @field_validator("decision", mode="before")
    @classmethod
    def _normalize_decision_choice(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("attempt_token", "csrf_token")
    @classmethod
    def _validate_non_blank_secret(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Token must not be blank.")
        return stripped

    @field_validator("correlation_id")
    @classmethod
    def _strip_correlation_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class PortalDecisionResult(BaseModel):
    """Result returned by ``PortalService.decide()`` (enforces INV-1)."""

    model_config = ConfigDict(frozen=True)

    attempt_id: UUID
    status: PortalAttemptStatus
    decision: PortalDecisionChoice
    correlation_id: str
    session_id: UUID | None = None
    session_lifecycle_state: SessionLifecycleState | None = None
    grant_action: GrantAction | None = None
    decline_action: DeclineAction | None = None

    @model_validator(mode="after")
    def _enforce_inv1_decision_contract(self) -> PortalDecisionResult:
        if self.decision == PortalDecisionChoice.ACCEPT:
            if self.status != PortalAttemptStatus.GRANT_INITIATED:
                raise ValueError("ACCEPT result must have status GRANT_INITIATED.")
            if self.grant_action is None or self.decline_action is not None:
                raise ValueError("ACCEPT result requires grant_action and no decline_action.")
            if self.session_id is None:
                raise ValueError("ACCEPT result requires a created session_id.")
            if self.session_lifecycle_state != SessionLifecycleState.PENDING:
                raise ValueError(
                    "INV-1 violation: session_lifecycle_state must be PENDING on GRANT_INITIATED."
                )
        elif self.decision == PortalDecisionChoice.DECLINE:
            if self.status != PortalAttemptStatus.DECLINED:
                raise ValueError("DECLINE result must have status DECLINED.")
            if self.decline_action is None or self.grant_action is not None:
                raise ValueError("DECLINE result requires decline_action and no grant_action.")
            if self.session_id is not None or self.session_lifecycle_state is not None:
                raise ValueError("DECLINE result must not create a network session.")
        return self


class PortalStatusResult(BaseModel):
    """Result returned by ``PortalService.get_status()`` (enforces INV-1)."""

    model_config = ConfigDict(frozen=True)

    attempt_id: UUID
    attempt_status: PortalAttemptStatus
    session_id: UUID | None = None
    session_lifecycle_state: SessionLifecycleState | None = None
    session_observation_state: SessionObservationState | None = None
    connected: bool
    expires_at: datetime
    started_at: datetime | None = None
    ended_at: datetime | None = None
    last_observed_at: datetime | None = None
    correlation_id: str
    checked_at: datetime

    @field_validator("expires_at", "checked_at")
    @classmethod
    def _validate_required_utc(cls, value: datetime) -> datetime:
        return _ensure_utc_required(value)

    @field_validator("started_at", "ended_at", "last_observed_at")
    @classmethod
    def _validate_optional_utc(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc_optional(value)

    @model_validator(mode="after")
    def _enforce_inv1_connected(self) -> PortalStatusResult:
        expected_connected = self.session_lifecycle_state == SessionLifecycleState.ACTIVE
        if self.connected != expected_connected:
            raise ValueError(
                "INV-1 violation: connected is True iff session_lifecycle_state == ACTIVE."
            )
        return self


__all__ = [
    "AtomicAttemptUpdateResult",
    "NetworkSessionRecord",
    "PortalAttemptRecord",
    "PortalDecisionChoice",
    "PortalDecisionInput",
    "PortalDecisionResult",
    "PortalEntryResult",
    "PortalStatusResult",
]
