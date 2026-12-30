"""Immutable DTOs for remote redirect revisions and dual HTTPS allowlists (CP2-07, Q4-Default)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from swm.db.enums import CampaignRevisionStatus, CampaignStatus


class CampaignRevisionRecordData(BaseModel):
    """Internal full projection of a ``campaign_revisions`` row."""

    model_config = ConfigDict(frozen=True)

    revision_id: UUID
    tenant_id: UUID
    campaign_id: UUID
    revision_no: int = Field(ge=1)
    portal_flow_config: dict[str, Any] = Field(default_factory=dict)
    policy_config: dict[str, Any] = Field(default_factory=dict)
    schedule_config: dict[str, Any] = Field(default_factory=dict)
    target_scope_json: dict[str, Any] = Field(default_factory=dict)
    priority: int = 0
    activated_at: datetime | None = None
    status: CampaignRevisionStatus
    created_at: datetime


class CampaignRecordData(BaseModel):
    """Internal full projection of a ``campaigns`` row."""

    model_config = ConfigDict(frozen=True)

    campaign_id: UUID
    tenant_id: UUID
    name: str
    is_default: bool = False
    status: CampaignStatus
    active_revision_id: UUID | None = None
    kpi_target_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    row_version: int = Field(ge=1)


class CampaignRevisionView(BaseModel):
    """Sanitized immutable campaign revision view exposed to admin UI."""

    model_config = ConfigDict(frozen=True)

    revision_id: UUID
    campaign_id: UUID
    revision_no: int = Field(ge=1)
    status: CampaignRevisionStatus
    priority: int = 0
    activated_at: datetime | None = None
    redirect_after_connect: str | None = None
    flow_type: str | None = None
    target_scope_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class CampaignSummaryView(BaseModel):
    """Summary view of a tenant campaign paired with its active published revision."""

    model_config = ConfigDict(frozen=True)

    campaign_id: UUID
    tenant_id: UUID
    name: str
    is_default: bool
    status: CampaignStatus
    active_revision_id: UUID | None = None
    active_revision_no: int | None = None
    redirect_after_connect: str | None = None
    flow_type: str | None = None
    target_scope_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    row_version: int = Field(ge=1)


class RedirectAllowlistView(BaseModel):
    """Tenant post-connect landing allowlist (strictly separated from Auth Grant hosts)."""

    model_config = ConfigDict(frozen=True)

    tenant_id: UUID
    allowed_redirect_hosts: list[str]
    source: Literal["env_default", "tenant_override"]
    updated_at: datetime | None = None


class RedirectRevisionResult(BaseModel):
    """Outcome of publishing a new immutable campaign revision for ``redirect_after_connect``."""

    model_config = ConfigDict(frozen=True)

    campaign: CampaignSummaryView
    revision: CampaignRevisionView
    previous_revision_id: UUID | None = None
    previous_revision_no: int | None = None


__all__ = [
    "CampaignRecordData",
    "CampaignRevisionRecordData",
    "CampaignRevisionView",
    "CampaignSummaryView",
    "RedirectAllowlistView",
    "RedirectRevisionResult",
]
