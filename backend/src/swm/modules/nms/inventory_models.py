"""Immutable DTOs and view models for NMS inventory, capabilities, and observations (CP2-04)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from swm.adapters.base import CapabilityState, GrantMethod
from swm.core.time import ensure_utc
from swm.db.enums import (
    ApHealthState,
    ApStatus,
    LocationStatus,
    LocationType,
    SessionLifecycleState,
    SessionObservationState,
)
from swm.modules.nms.config import DEFAULT_SESSION_STALE_SECONDS

LOCATION_TYPE_RANK: dict[LocationType, int] = {
    LocationType.SITE: 0,
    LocationType.BUILDING: 1,
    LocationType.FLOOR: 2,
    LocationType.ZONE: 3,
}

RUNBOOK_TIER2_REF = "Planning/07-snapshot-rollback-and-recovery-strategy.md#3.1"


def mask_mac_hash(mac_hash: str | None) -> str | None:
    """Return a non-reversible short display mask for a stored MAC HMAC digest (INV-4)."""
    if mac_hash is None:
        return None
    stripped = mac_hash.strip()
    if not stripped:
        return None
    if ":" in stripped:
        version, digest = stripped.split(":", 1)
        if len(digest) >= 12 and version:
            return f"{version}:{digest[:6]}...{digest[-4:]}"
        return "***"
    if len(stripped) >= 12:
        return f"{stripped[:6]}...{stripped[-4:]}"
    return "***"


class LocationEntity(BaseModel):
    """Full projection of a ``locations`` row."""

    model_config = ConfigDict(frozen=True)

    location_id: UUID
    tenant_id: UUID
    parent_id: UUID | None = None
    location_code: str
    name: str
    type: LocationType
    address: str | None = None
    city_code: str | None = None
    region_code: str | None = None
    geo_lat: Decimal | None = None
    geo_lng: Decimal | None = None
    timezone: str | None = None
    status: LocationStatus
    created_at: datetime
    updated_at: datetime
    row_version: int = Field(ge=1)


class LocationTreeNode(BaseModel):
    """Recursive tree representation of a ``LocationEntity``."""

    model_config = ConfigDict(frozen=True)

    location_id: UUID
    tenant_id: UUID
    parent_id: UUID | None = None
    location_code: str
    name: str
    type: LocationType
    address: str | None = None
    city_code: str | None = None
    region_code: str | None = None
    geo_lat: Decimal | None = None
    geo_lng: Decimal | None = None
    timezone: str | None = None
    status: LocationStatus
    created_at: datetime
    updated_at: datetime
    row_version: int = Field(ge=1)
    children: list[LocationTreeNode] = Field(default_factory=list)


class LocationListResult(BaseModel):
    """Flat and hierarchical representation of authorized locations."""

    model_config = ConfigDict(frozen=True)

    items: list[LocationEntity]
    tree: list[LocationTreeNode]
    total: int = Field(ge=0)


class AccessPointEntity(BaseModel):
    """Full internal projection of an ``access_points`` row (never returned raw to clients)."""

    model_config = ConfigDict(frozen=True)

    ap_id: UUID
    tenant_id: UUID
    location_id: UUID
    vendor_code: str
    model_code: str | None = None
    ap_identifier: str
    ap_mac_hash: str | None = None
    ssid_map: dict[str, str] = Field(default_factory=dict)
    capability_profile_json: dict[str, Any] = Field(default_factory=dict)
    allowed_grant_hosts_json: tuple[str, ...] = ()
    adapter_version: str | None = None
    health_state: ApHealthState = ApHealthState.UNKNOWN
    last_observed_at: datetime | None = None
    status: ApStatus = ApStatus.ACTIVE
    created_at: datetime
    updated_at: datetime
    row_version: int = Field(ge=1)


class CapabilityMatrixView(BaseModel):
    """Truthful capability matrix exposed to admin UI without vendor branching (INV-3, INV-5)."""

    model_config = ConfigDict(frozen=True)

    vendor_code: str
    adapter_version: str
    tier1: dict[str, CapabilityState]
    tier2: dict[str, CapabilityState]
    grant_methods: list[GrantMethod]
    tier2_actions_enabled: dict[str, bool]
    manual_runbook_required: bool
    runbook_ref: str = RUNBOOK_TIER2_REF
    notes: str = ""


class VendorCatalogEntry(BaseModel):
    """Registered adapter capability summary returned by ``GET /api/v1/admin/vendors``."""

    model_config = ConfigDict(frozen=True)

    vendor_code: str
    adapter_version: str
    tier1: dict[str, CapabilityState]
    tier2: dict[str, CapabilityState]
    grant_methods: list[GrantMethod]
    tier2_actions_enabled: dict[str, bool]
    manual_runbook_required: bool
    runbook_ref: str = RUNBOOK_TIER2_REF
    notes: str = ""


class ApObservationSummary(BaseModel):
    """Device-level observation truth kept strictly separate from ``network_sessions``."""

    model_config = ConfigDict(frozen=True)

    health_state: ApHealthState
    telemetry_capability_state: CapabilityState
    last_observed_at: datetime | None = None


class AccessPointView(BaseModel):
    """Sanitized AP representation exposed by admin NMS endpoints (INV-3, INV-4)."""

    model_config = ConfigDict(frozen=True)

    ap_id: UUID
    tenant_id: UUID
    location_id: UUID
    vendor_code: str
    model_code: str | None = None
    ap_identifier: str
    ap_mac_hash_masked: str | None = None
    has_ap_mac_hash: bool = False
    ssid_map: dict[str, str] = Field(default_factory=dict)
    allowed_grant_hosts_json: list[str] = Field(default_factory=list)
    adapter_version: str | None = None
    health_state: ApHealthState
    telemetry_capability_state: CapabilityState
    last_observed_at: datetime | None = None
    status: ApStatus
    capability_matrix: CapabilityMatrixView
    capability_profile_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    row_version: int = Field(ge=1)


class NmsSessionRecord(BaseModel):
    """Raw internal projection of a ``network_sessions`` row for NMS observation views."""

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
    created_at: datetime
    updated_at: datetime
    row_version: int = Field(default=1, ge=1)


class ApSessionView(BaseModel):
    """Session observation view separating ``lifecycle_state`` and ``observation_state``."""

    model_config = ConfigDict(frozen=True)

    session_id: UUID
    attempt_id: UUID
    ap_id: UUID
    external_session_id: str | None = None
    lifecycle_state: SessionLifecycleState
    observation_state: SessionObservationState
    stored_observation_state: SessionObservationState
    started_at: datetime | None = None
    ended_at: datetime | None = None
    last_observed_at: datetime | None = None
    observation_age_seconds: int | None = Field(default=None, ge=0)
    end_reason: str | None = None
    bytes_in: int = Field(default=0, ge=0)
    bytes_out: int = Field(default=0, ge=0)
    created_at: datetime
    updated_at: datetime


class ApSessionsPage(BaseModel):
    """Paginated AP session list paired with device-level AP observation truth."""

    model_config = ConfigDict(frozen=True)

    ap_id: UUID
    tenant_id: UUID
    ap_observation: ApObservationSummary
    stale_threshold_seconds: int = Field(ge=1)
    data_as_of: datetime
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
    items: list[ApSessionView]


def classify_nms_session_observation(
    session: NmsSessionRecord,
    *,
    now: datetime,
    stale_after_seconds: int = DEFAULT_SESSION_STALE_SECONDS,
) -> tuple[SessionObservationState, int | None]:
    """Compute effective ``observation_state`` and age in seconds without altering lifecycle.

    - ``PENDING`` always reports ``UNKNOWN`` (INV-1).
    - ``ACTIVE`` transitions to ``STALE`` only when age is strictly greater than
      ``stale_after_seconds`` (default 960s > Session-Timeout 900s).
    - ``ENDED`` / ``FAILED`` preserve stored ``observation_state``.
    """
    now_utc = ensure_utc(now)

    if session.lifecycle_state == SessionLifecycleState.PENDING:
        return SessionObservationState.UNKNOWN, None

    if session.lifecycle_state in (SessionLifecycleState.ENDED, SessionLifecycleState.FAILED):
        age_s: int | None = None
        if session.last_observed_at is not None:
            age_s = max(0, int((now_utc - ensure_utc(session.last_observed_at)).total_seconds()))
        return session.observation_state, age_s

    reference = session.last_observed_at or session.started_at
    if reference is None:
        return SessionObservationState.UNKNOWN, None

    age_seconds = max(0, int((now_utc - ensure_utc(reference)).total_seconds()))
    if age_seconds > stale_after_seconds:
        return SessionObservationState.STALE, age_seconds
    return SessionObservationState.FRESH, age_seconds


__all__ = [
    "LOCATION_TYPE_RANK",
    "RUNBOOK_TIER2_REF",
    "AccessPointEntity",
    "AccessPointView",
    "ApObservationSummary",
    "ApSessionView",
    "ApSessionsPage",
    "CapabilityMatrixView",
    "LocationEntity",
    "LocationListResult",
    "LocationTreeNode",
    "NmsSessionRecord",
    "VendorCatalogEntry",
    "classify_nms_session_observation",
    "mask_mac_hash",
]
