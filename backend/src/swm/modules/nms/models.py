"""Immutable DTOs and server-authoritative binding models for NMS."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from swm.db.enums import ApStatus, LocationStatus, LocationType, TenantStatus


class TenantRecord(BaseModel):
    """Server-side tenant projection used by NMS."""

    model_config = ConfigDict(frozen=True)

    tenant_id: uuid.UUID
    tenant_code: str
    status: TenantStatus
    timezone: str
    locale: str
    mac_hash_key_ref: str | None = None


class LocationRecord(BaseModel):
    """Server-side location projection used by NMS."""

    model_config = ConfigDict(frozen=True)

    location_id: uuid.UUID
    tenant_id: uuid.UUID
    parent_id: uuid.UUID | None = None
    location_code: str
    type: LocationType
    timezone: str | None = None
    status: LocationStatus = LocationStatus.ACTIVE


class AccessPointRecord(BaseModel):
    """Server-side access point projection used by NMS."""

    model_config = ConfigDict(frozen=True)

    ap_id: uuid.UUID
    tenant_id: uuid.UUID
    location_id: uuid.UUID
    vendor_code: str
    ap_identifier: str
    ap_mac_hash: str | None = None
    ssid_map: Mapping[str, Any] = Field(default_factory=dict)
    capability_profile_json: Mapping[str, Any] = Field(default_factory=dict)
    allowed_grant_hosts_json: Sequence[Any] = Field(default_factory=tuple)
    adapter_version: str | None = None
    status: ApStatus = ApStatus.ACTIVE
    ap_groups: tuple[str, ...] = ()


class ApBindingBundle(BaseModel):
    """Joined Tenant + Location + AccessPoint records returned by ApRepository."""

    model_config = ConfigDict(frozen=True)

    tenant: TenantRecord
    location: LocationRecord
    access_point: AccessPointRecord


class ResolvedApContext(BaseModel):
    """Server-authoritative AP/Location/Tenant context (INV-2, INV-5)."""

    model_config = ConfigDict(frozen=True)

    tenant_id: uuid.UUID
    tenant_code: str
    tenant_timezone: str
    tenant_locale: str
    location_id: uuid.UUID
    location_code: str
    location_type: LocationType
    location_timezone: str
    location_path: tuple[uuid.UUID, ...]
    ap_id: uuid.UUID
    ap_identifier: str
    vendor_code: str
    allowed_grant_hosts: tuple[str, ...]
    ssid_map: dict[str, str] = Field(default_factory=dict)
    resolved_ssid: str | None = None
    ap_groups: tuple[str, ...] = ()
    capability_profile: dict[str, Any] = Field(default_factory=dict)
    mac_hash_key_ref: str | None = None
    adapter_version: str | None = None

    @property
    def effective_timezone(self) -> str:
        """Return effective IANA timezone for this AP's location (or tenant fallback)."""
        return self.location_timezone


__all__ = [
    "AccessPointRecord",
    "ApBindingBundle",
    "LocationRecord",
    "ResolvedApContext",
    "TenantRecord",
]
