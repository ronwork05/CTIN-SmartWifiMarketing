"""Device-agnostic DTOs and target protocols for CMS campaign resolution (SDD §1.2, §4.3)."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from swm.db.enums import CampaignRevisionStatus, CampaignStatus


class TargetScopeKind(StrEnum):
    """Supported campaign target scopes ordered from broadest to most specific."""

    ALL_TENANT = "ALL_TENANT"
    LOCATION = "LOCATION"
    GROUP = "GROUP"
    AP = "AP"


TARGET_SCOPE_RANKS: dict[TargetScopeKind, int] = {
    TargetScopeKind.ALL_TENANT: 1,
    TargetScopeKind.LOCATION: 2,
    TargetScopeKind.GROUP: 3,
    TargetScopeKind.AP: 4,
}


@runtime_checkable
class CampaignTargetApProtocol(Protocol):
    """Minimal device-agnostic AP target view required by CampaignResolver (INV-5)."""

    @property
    def tenant_id(self) -> uuid.UUID: ...

    @property
    def ap_id(self) -> uuid.UUID: ...

    @property
    def location_id(self) -> uuid.UUID: ...

    @property
    def location_path(self) -> tuple[uuid.UUID, ...]: ...

    @property
    def ap_groups(self) -> tuple[str, ...]: ...

    @property
    def effective_timezone(self) -> str: ...


class CampaignTargetContext(BaseModel):
    """Standalone target DTO implementing CampaignTargetApProtocol."""

    model_config = ConfigDict(frozen=True)

    tenant_id: uuid.UUID
    ap_id: uuid.UUID
    location_id: uuid.UUID
    location_path: tuple[uuid.UUID, ...]
    ap_groups: tuple[str, ...] = ()
    effective_timezone: str = "Etc/UTC"


class CampaignCandidateRecord(BaseModel):
    """Active campaign + published revision projection loaded from persistence."""

    model_config = ConfigDict(frozen=True)

    tenant_id: uuid.UUID
    campaign_id: uuid.UUID
    campaign_name: str
    is_default: bool
    campaign_status: CampaignStatus
    revision_id: uuid.UUID
    revision_no: int
    revision_status: CampaignRevisionStatus
    priority: int
    activated_at: datetime | None
    portal_flow_config: dict[str, Any] = Field(default_factory=dict)
    policy_config: dict[str, Any] = Field(default_factory=dict)
    schedule_config: dict[str, Any] = Field(default_factory=dict)
    target_scope_json: dict[str, Any] = Field(default_factory=dict)


class TargetSpecificity(BaseModel):
    """Computed specificity of a matched target_scope_json."""

    model_config = ConfigDict(frozen=True)

    scope: TargetScopeKind
    scope_rank: int
    location_depth: int = 0
    ssid_specific: bool = False

    def as_tuple(self) -> tuple[int, int, int]:
        """Return comparable specificity tuple (higher wins)."""
        return (self.scope_rank, self.location_depth, 1 if self.ssid_specific else 0)


class ResolvedCampaign(BaseModel):
    """Deterministic output of CampaignResolver.resolve()."""

    model_config = ConfigDict(frozen=True)

    tenant_id: uuid.UUID
    campaign_id: uuid.UUID
    campaign_name: str
    revision_id: uuid.UUID
    revision_no: int
    is_default: bool
    is_fallback: bool
    priority: int
    activated_at: datetime
    specificity: TargetSpecificity
    portal_flow_config: dict[str, Any]
    policy_config: dict[str, Any]
    tie_detected: bool = False
    tied_campaign_ids: tuple[uuid.UUID, ...] = ()


__all__ = [
    "TARGET_SCOPE_RANKS",
    "CampaignCandidateRecord",
    "CampaignTargetApProtocol",
    "CampaignTargetContext",
    "ResolvedCampaign",
    "TargetScopeKind",
    "TargetSpecificity",
]
