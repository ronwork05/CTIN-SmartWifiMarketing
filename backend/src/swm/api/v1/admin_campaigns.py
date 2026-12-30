"""Admin CMS API endpoints: remote redirect revisions & dual HTTPS allowlists (CP2-07).

All routes:
- Enforce ``swm_admin_session`` authentication and ``campaign.manage`` RBAC permission.
- Require ``X-CSRF-Token`` double-submit on every mutating method (``POST`` / ``PUT``).
- Reject client-supplied ``tenant_id`` via ``extra="forbid"`` (INV-2).
- Strictly separate ``allowed_grant_hosts_json`` (Auth Grant) from ``allowed_redirect_hosts``.
"""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from swm.api.deps import AppRuntime, get_db_session, get_runtime
from swm.api.errors import resolve_request_correlation_id
from swm.api.v1.admin_nms import get_nms_inventory_service
from swm.api.v1.auth import require_permissions
from swm.core.auth_rbac import AdminPrincipal
from swm.core.errors import FailClosedError
from swm.db.enums import AdminPermission, ApStatus
from swm.modules.analytics.audit import AuditLogger
from swm.modules.cms.admin_models import (
    CampaignRevisionView,
    CampaignSummaryView,
    RedirectAllowlistView,
    RedirectRevisionResult,
)
from swm.modules.cms.admin_repository import SqlAlchemyCmsAdminRepository
from swm.modules.cms.admin_service import CmsAdminService, resolve_default_redirect_hosts
from swm.modules.nms.inventory_service import NmsInventoryService

router = APIRouter(prefix="/api/v1/admin", tags=["admin-campaigns"])

_NO_STORE_HEADER_VALUE = "no-store, no-cache, must-revalidate"


class ApGrantAllowlistSummary(BaseModel):
    """Per-AP Auth Grant allowlist summary returned alongside the tenant redirect allowlist."""

    model_config = ConfigDict(frozen=True)

    ap_id: UUID
    location_id: UUID
    ap_identifier: str
    vendor_code: str
    status: ApStatus
    row_version: int = Field(ge=1)
    allowed_grant_hosts_json: list[str]
    ssid_map: dict[str, str] = Field(default_factory=dict)


class DualAllowlistView(BaseModel):
    """Combined read-only view clearly separating landing vs Auth Grant HTTPS allowlists."""

    model_config = ConfigDict(frozen=True)

    redirect_allowlist: RedirectAllowlistView
    grant_allowlists: list[ApGrantAllowlistSummary]


class RedirectRevisionRequest(BaseModel):
    """Strict payload for ``POST /api/v1/admin/campaigns/{campaign_id}/redirect-revision``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    row_version: int = Field(ge=1)
    redirect_after_connect: str = Field(min_length=8, max_length=2048)
    snapshot_confirmed: bool = False
    snapshot_ref: str | None = Field(default=None, max_length=128)


class RedirectAllowlistUpdateRequest(BaseModel):
    """Strict payload for ``PUT /api/v1/admin/allowlists/redirect-hosts``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed_redirect_hosts: list[str] = Field(min_length=1, max_length=64)
    snapshot_confirmed: bool = False
    snapshot_ref: str | None = Field(default=None, max_length=128)


async def _maybe_await(value: Any) -> Any:
    if isinstance(value, Awaitable):
        return await value
    return value


async def get_cms_admin_service(
    request: Request,
    _runtime: Annotated[AppRuntime, Depends(get_runtime)],
    session: Annotated[AsyncSession | None, Depends(get_db_session)],
) -> CmsAdminService:
    """Resolve ``CmsAdminService`` (supports test provider override on ``app.state``)."""
    provider = getattr(request.app.state, "cms_admin_service_provider", None)
    if callable(provider):
        service: CmsAdminService = await _maybe_await(provider())
        return service
    if session is None:
        raise FailClosedError("Database session unavailable under fail-closed policy.")
    return CmsAdminService(
        SqlAlchemyCmsAdminRepository(session),
        default_redirect_hosts=resolve_default_redirect_hosts(),
        audit_writer=AuditLogger.from_session(session),
    )


def _set_no_store(response: Response) -> None:
    response.headers["Cache-Control"] = _NO_STORE_HEADER_VALUE


@router.get(
    "/campaigns",
    response_model=list[CampaignSummaryView],
    summary="List tenant campaigns with active published revision redirect target",
)
async def list_campaigns(
    response: Response,
    principal: Annotated[
        AdminPrincipal, Depends(require_permissions(AdminPermission.CAMPAIGN_MANAGE))
    ],
    cms_service: Annotated[CmsAdminService, Depends(get_cms_admin_service)],
) -> list[CampaignSummaryView]:
    _set_no_store(response)
    return await cms_service.list_campaigns(principal)


@router.get(
    "/campaigns/{campaign_id}/revisions",
    response_model=list[CampaignRevisionView],
    summary="List immutable revision history for a campaign",
)
async def list_campaign_revisions(
    response: Response,
    campaign_id: UUID,
    principal: Annotated[
        AdminPrincipal, Depends(require_permissions(AdminPermission.CAMPAIGN_MANAGE))
    ],
    cms_service: Annotated[CmsAdminService, Depends(get_cms_admin_service)],
) -> list[CampaignRevisionView]:
    _set_no_store(response)
    return await cms_service.list_campaign_revisions(principal, campaign_id)


@router.post(
    "/campaigns/{campaign_id}/redirect-revision",
    response_model=RedirectRevisionResult,
    summary="Publish an immutable campaign revision changing only redirect_after_connect",
)
async def publish_redirect_revision(
    request: Request,
    response: Response,
    campaign_id: UUID,
    body: RedirectRevisionRequest,
    principal: Annotated[
        AdminPrincipal, Depends(require_permissions(AdminPermission.CAMPAIGN_MANAGE))
    ],
    cms_service: Annotated[CmsAdminService, Depends(get_cms_admin_service)],
) -> RedirectRevisionResult:
    _set_no_store(response)
    return await cms_service.publish_redirect_revision(
        principal,
        campaign_id,
        row_version=body.row_version,
        redirect_after_connect=body.redirect_after_connect,
        snapshot_confirmed=body.snapshot_confirmed,
        snapshot_ref=body.snapshot_ref,
        correlation_id=resolve_request_correlation_id(request),
    )


@router.get(
    "/allowlists",
    response_model=DualAllowlistView,
    summary="Inspect separated post-connect landing allowlist vs AP Auth Grant allowlists",
)
async def get_dual_allowlists(
    response: Response,
    principal: Annotated[
        AdminPrincipal, Depends(require_permissions(AdminPermission.CAMPAIGN_MANAGE))
    ],
    cms_service: Annotated[CmsAdminService, Depends(get_cms_admin_service)],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> DualAllowlistView:
    _set_no_store(response)
    redirect_allowlist = await cms_service.get_redirect_allowlist(principal)
    ap_views = await nms_service.list_access_points(principal, include_retired=False)
    grant_allowlists = [
        ApGrantAllowlistSummary(
            ap_id=ap.ap_id,
            location_id=ap.location_id,
            ap_identifier=ap.ap_identifier,
            vendor_code=ap.vendor_code,
            status=ap.status,
            row_version=ap.row_version,
            allowed_grant_hosts_json=list(ap.allowed_grant_hosts_json),
            ssid_map=dict(ap.ssid_map),
        )
        for ap in ap_views
    ]
    return DualAllowlistView(
        redirect_allowlist=redirect_allowlist,
        grant_allowlists=grant_allowlists,
    )


@router.put(
    "/allowlists/redirect-hosts",
    response_model=RedirectAllowlistView,
    summary="Update tenant post-connect landing allowlist (disjoint from Auth Grant hosts)",
)
async def update_redirect_allowlist(
    request: Request,
    response: Response,
    body: RedirectAllowlistUpdateRequest,
    principal: Annotated[
        AdminPrincipal, Depends(require_permissions(AdminPermission.CAMPAIGN_MANAGE))
    ],
    cms_service: Annotated[CmsAdminService, Depends(get_cms_admin_service)],
) -> RedirectAllowlistView:
    _set_no_store(response)
    return await cms_service.update_redirect_allowlist(
        principal,
        allowed_redirect_hosts=body.allowed_redirect_hosts,
        snapshot_confirmed=body.snapshot_confirmed,
        snapshot_ref=body.snapshot_ref,
        correlation_id=resolve_request_correlation_id(request),
    )


__all__ = [
    "RedirectAllowlistUpdateRequest",
    "RedirectRevisionRequest",
    "get_cms_admin_service",
    "router",
]
