"""Admin NMS API endpoints: soft CRUD inventory, Capability Matrix, and RADIUS observation (CP2-04).

All routes:
- Authenticate via Batch 1 ``swm_admin_session`` cookie and enforce ``nms.view`` / ``nms.manage``.
- Require ``X-CSRF-Token`` double-submit on every mutating method (``POST`` / ``PATCH``).
- Reject client-supplied ``tenant_id`` / ``health_state`` via ``extra="forbid"`` (INV-2).
- Never expose hard-delete (``DELETE``) endpoints, raw MACs, or RADIUS shared secrets (INV-4).
"""

from __future__ import annotations

from collections.abc import Awaitable
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from swm.api.deps import AppRuntime, get_db_session, get_runtime
from swm.api.errors import resolve_request_correlation_id
from swm.api.v1.auth import require_permissions
from swm.core.auth_rbac import AdminPrincipal
from swm.core.errors import FailClosedError
from swm.db.enums import (
    AdminPermission,
    ApStatus,
    LocationStatus,
    LocationType,
    SessionLifecycleState,
    SessionObservationState,
)
from swm.modules.analytics.audit import AuditLogger
from swm.modules.cms.admin_repository import SqlAlchemyCmsAdminRepository
from swm.modules.cms.admin_service import CmsAdminService, resolve_default_redirect_hosts
from swm.modules.nms.config import NmsConfig, resolve_nms_config
from swm.modules.nms.inventory_models import (
    AccessPointView,
    ApSessionsPage,
    CapabilityMatrixView,
    LocationEntity,
    LocationListResult,
    VendorCatalogEntry,
)
from swm.modules.nms.inventory_repository import SqlAlchemyNmsInventoryRepository
from swm.modules.nms.inventory_service import NmsInventoryService

router = APIRouter(prefix="/api/v1/admin", tags=["admin-nms"])

_NO_STORE_HEADER_VALUE = "no-store, no-cache, must-revalidate"


class LocationCreateRequest(BaseModel):
    """Strict payload for ``POST /api/v1/admin/locations`` (no client ``tenant_id``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    parent_id: UUID | None = None
    location_code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    type: LocationType
    address: str | None = Field(default=None, max_length=500)
    city_code: str | None = Field(default=None, max_length=32)
    region_code: str | None = Field(default=None, max_length=32)
    geo_lat: Decimal | None = None
    geo_lng: Decimal | None = None
    timezone: str | None = Field(default=None, max_length=64)
    status: LocationStatus = LocationStatus.ACTIVE
    snapshot_ref: str | None = Field(default=None, max_length=128)


class LocationUpdateRequest(BaseModel):
    """Strict optimistic-lock payload for ``PATCH /api/v1/admin/locations/{location_id}``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    row_version: int = Field(ge=1)
    parent_id: UUID | None = None
    location_code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    type: LocationType | None = None
    address: str | None = Field(default=None, max_length=500)
    city_code: str | None = Field(default=None, max_length=32)
    region_code: str | None = Field(default=None, max_length=32)
    geo_lat: Decimal | None = None
    geo_lng: Decimal | None = None
    timezone: str | None = Field(default=None, max_length=64)
    status: LocationStatus | None = None
    snapshot_ref: str | None = Field(default=None, max_length=128)


class LocationArchiveRequest(BaseModel):
    """Strict payload for ``POST /api/v1/admin/locations/{location_id}/archive``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    row_version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=256)
    snapshot_ref: str | None = Field(default=None, max_length=128)


class AccessPointCreateRequest(BaseModel):
    """Strict payload for ``POST /api/v1/admin/access-points`` (no client ``tenant_id``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    location_id: UUID
    vendor_code: str = Field(min_length=1, max_length=64)
    model_code: str | None = Field(default=None, max_length=64)
    ap_identifier: str = Field(min_length=1, max_length=128)
    ap_mac: str | None = Field(default=None, max_length=32)
    ap_mac_hash: str | None = Field(default=None, max_length=160)
    ssid_map: dict[str, str] = Field(default_factory=dict)
    allowed_grant_hosts_json: list[str] = Field(min_length=1)
    status: ApStatus = ApStatus.ACTIVE
    snapshot_ref: str | None = Field(default=None, max_length=128)


class AccessPointUpdateRequest(BaseModel):
    """Strict optimistic-lock payload for ``PATCH /api/v1/admin/access-points/{ap_id}``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    row_version: int = Field(ge=1)
    location_id: UUID | None = None
    vendor_code: str | None = Field(default=None, min_length=1, max_length=64)
    model_code: str | None = Field(default=None, max_length=64)
    ap_identifier: str | None = Field(default=None, min_length=1, max_length=128)
    ap_mac: str | None = Field(default=None, max_length=32)
    ap_mac_hash: str | None = Field(default=None, max_length=160)
    ssid_map: dict[str, str] | None = None
    allowed_grant_hosts_json: list[str] | None = None
    status: ApStatus | None = None
    snapshot_ref: str | None = Field(default=None, max_length=128)


class AccessPointRetireRequest(BaseModel):
    """Strict payload for ``POST /api/v1/admin/access-points/{ap_id}/retire``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    row_version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=256)
    snapshot_ref: str | None = Field(default=None, max_length=128)


def _get_nms_config(request: Request) -> NmsConfig:
    cached = getattr(request.app.state, "nms_config", None)
    if isinstance(cached, NmsConfig):
        return cached
    resolved = resolve_nms_config()
    request.app.state.nms_config = resolved
    return resolved


async def _maybe_await(value: Any) -> Any:
    if isinstance(value, Awaitable):
        return await value
    return value


async def get_nms_inventory_service(
    request: Request,
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    session: Annotated[AsyncSession | None, Depends(get_db_session)],
) -> NmsInventoryService:
    """Resolve ``NmsInventoryService`` (supports test provider override on ``app.state``)."""
    provider = getattr(request.app.state, "nms_inventory_service_provider", None)
    if callable(provider):
        service: NmsInventoryService = await _maybe_await(provider())
        return service
    if session is None:
        raise FailClosedError("Database session unavailable under fail-closed policy.")
    nms_config = _get_nms_config(request)
    cms_service = CmsAdminService(
        SqlAlchemyCmsAdminRepository(session),
        default_redirect_hosts=resolve_default_redirect_hosts(),
    )
    return NmsInventoryService(
        SqlAlchemyNmsInventoryRepository(session),
        runtime.adapter_registry,
        mac_hash_pepper=runtime.settings.mac_hash_pepper.get_secret_value(),
        mac_hash_key_version=runtime.settings.mac_hash_key_version,
        nms_config=nms_config,
        audit_writer=AuditLogger.from_session(session),
        redirect_hosts_provider=cms_service.list_effective_redirect_hosts_for_tenant,
    )


def _set_no_store(response: Response) -> None:
    response.headers["Cache-Control"] = _NO_STORE_HEADER_VALUE


# --- Vendor Catalog ---


@router.get(
    "/vendors",
    response_model=list[VendorCatalogEntry],
    summary="List registered VendorAdapter catalog entries and capabilities",
)
async def list_vendors(
    response: Response,
    _principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_VIEW))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> list[VendorCatalogEntry]:
    _set_no_store(response)
    return nms_service.list_vendors()


# --- Locations Soft CRUD (no DELETE) ---


@router.get(
    "/locations",
    response_model=LocationListResult,
    summary="List authorized locations as both flat items and SITE->BUILDING->FLOOR->ZONE tree",
)
async def list_locations(
    response: Response,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_VIEW))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
    location_status: Annotated[LocationStatus | None, Query(alias="status")] = None,
    location_type: Annotated[LocationType | None, Query(alias="type")] = None,
    include_archived: Annotated[bool, Query()] = True,
) -> LocationListResult:
    _set_no_store(response)
    return await nms_service.list_locations(
        principal,
        status=location_status,
        location_type=location_type,
        include_archived=include_archived,
    )


@router.post(
    "/locations",
    response_model=LocationEntity,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new location node in the authorized tenant hierarchy",
)
async def create_location(
    request: Request,
    response: Response,
    body: LocationCreateRequest,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_MANAGE))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> LocationEntity:
    _set_no_store(response)
    return await nms_service.create_location(
        principal,
        parent_id=body.parent_id,
        location_code=body.location_code,
        name=body.name,
        location_type=body.type,
        address=body.address,
        city_code=body.city_code,
        region_code=body.region_code,
        geo_lat=body.geo_lat,
        geo_lng=body.geo_lng,
        timezone=body.timezone,
        status=body.status,
        snapshot_ref=body.snapshot_ref,
        correlation_id=resolve_request_correlation_id(request),
    )


@router.get(
    "/locations/{location_id}",
    response_model=LocationEntity,
    summary="Get a single authorized location by ID",
)
async def get_location(
    response: Response,
    location_id: UUID,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_VIEW))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> LocationEntity:
    _set_no_store(response)
    return await nms_service.get_location(principal, location_id)


@router.patch(
    "/locations/{location_id}",
    response_model=LocationEntity,
    summary="Update a location with row_version optimistic locking (409 on conflict)",
)
async def update_location(
    request: Request,
    response: Response,
    location_id: UUID,
    body: LocationUpdateRequest,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_MANAGE))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> LocationEntity:
    _set_no_store(response)
    return await nms_service.update_location(
        principal,
        location_id,
        row_version=body.row_version,
        fields_set=frozenset(body.model_fields_set),
        parent_id=body.parent_id,
        location_code=body.location_code,
        name=body.name,
        location_type=body.type,
        address=body.address,
        city_code=body.city_code,
        region_code=body.region_code,
        geo_lat=body.geo_lat,
        geo_lng=body.geo_lng,
        timezone=body.timezone,
        status=body.status,
        snapshot_ref=body.snapshot_ref,
        correlation_id=resolve_request_correlation_id(request),
    )


@router.post(
    "/locations/{location_id}/archive",
    response_model=LocationEntity,
    summary="Soft-archive a location with row_version optimistic locking (hard delete forbidden)",
)
async def archive_location(
    request: Request,
    response: Response,
    location_id: UUID,
    body: LocationArchiveRequest,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_MANAGE))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> LocationEntity:
    _set_no_store(response)
    return await nms_service.archive_location(
        principal,
        location_id,
        row_version=body.row_version,
        reason=body.reason,
        snapshot_ref=body.snapshot_ref,
        correlation_id=resolve_request_correlation_id(request),
    )


# --- Access Points Soft CRUD (no DELETE) ---


@router.get(
    "/access-points",
    response_model=list[AccessPointView],
    summary="List authorized access points with capability matrix and masked MAC hash",
)
async def list_access_points(
    response: Response,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_VIEW))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
    location_id: Annotated[UUID | None, Query()] = None,
    include_descendants: Annotated[bool, Query()] = False,
    ap_status: Annotated[ApStatus | None, Query(alias="status")] = None,
    vendor_code: Annotated[str | None, Query()] = None,
    include_retired: Annotated[bool, Query()] = True,
) -> list[AccessPointView]:
    _set_no_store(response)
    return await nms_service.list_access_points(
        principal,
        location_id=location_id,
        include_descendants=include_descendants,
        status=ap_status,
        adapter_code=vendor_code,
        include_retired=include_retired,
    )


@router.post(
    "/access-points",
    response_model=AccessPointView,
    status_code=status.HTTP_201_CREATED,
    summary="Create an access point validated against AdapterRegistry and grant host allowlist",
)
async def create_access_point(
    request: Request,
    response: Response,
    body: AccessPointCreateRequest,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_MANAGE))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> AccessPointView:
    _set_no_store(response)
    return await nms_service.create_access_point(
        principal,
        location_id=body.location_id,
        vendor_code=body.vendor_code,
        model_code=body.model_code,
        ap_identifier=body.ap_identifier,
        ap_mac=body.ap_mac,
        ap_mac_hash=body.ap_mac_hash,
        ssid_map=body.ssid_map,
        allowed_grant_hosts_json=body.allowed_grant_hosts_json,
        status=body.status,
        snapshot_ref=body.snapshot_ref,
        correlation_id=resolve_request_correlation_id(request),
    )


@router.get(
    "/access-points/{ap_id}",
    response_model=AccessPointView,
    summary="Get a single authorized access point with truthful capability matrix",
)
async def get_access_point(
    response: Response,
    ap_id: UUID,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_VIEW))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> AccessPointView:
    _set_no_store(response)
    return await nms_service.get_access_point(principal, ap_id)


@router.patch(
    "/access-points/{ap_id}",
    response_model=AccessPointView,
    summary="Update an access point with row_version optimistic locking (409 on conflict)",
)
async def update_access_point(
    request: Request,
    response: Response,
    ap_id: UUID,
    body: AccessPointUpdateRequest,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_MANAGE))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> AccessPointView:
    _set_no_store(response)
    return await nms_service.update_access_point(
        principal,
        ap_id,
        row_version=body.row_version,
        fields_set=frozenset(body.model_fields_set),
        location_id=body.location_id,
        vendor_code=body.vendor_code,
        model_code=body.model_code,
        ap_identifier=body.ap_identifier,
        ap_mac=body.ap_mac,
        ap_mac_hash=body.ap_mac_hash,
        ssid_map=body.ssid_map,
        allowed_grant_hosts_json=body.allowed_grant_hosts_json,
        status=body.status,
        snapshot_ref=body.snapshot_ref,
        correlation_id=resolve_request_correlation_id(request),
    )


@router.post(
    "/access-points/{ap_id}/retire",
    response_model=AccessPointView,
    summary=(
        "Soft-retire an access point with row_version optimistic locking (hard delete forbidden)"
    ),
)
async def retire_access_point(
    request: Request,
    response: Response,
    ap_id: UUID,
    body: AccessPointRetireRequest,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_MANAGE))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> AccessPointView:
    _set_no_store(response)
    return await nms_service.retire_access_point(
        principal,
        ap_id,
        row_version=body.row_version,
        reason=body.reason,
        snapshot_ref=body.snapshot_ref,
        correlation_id=resolve_request_correlation_id(request),
    )


# --- Capability Matrix & RADIUS Observation ---


@router.get(
    "/access-points/{ap_id}/capabilities",
    response_model=CapabilityMatrixView,
    summary="Get truthful Capability Matrix for an access point (INV-3, INV-5)",
)
async def get_access_point_capabilities(
    response: Response,
    ap_id: UUID,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_VIEW))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
) -> CapabilityMatrixView:
    _set_no_store(response)
    return await nms_service.get_access_point_capabilities(principal, ap_id)


@router.get(
    "/access-points/{ap_id}/sessions",
    response_model=ApSessionsPage,
    summary="List recent RADIUS-observed sessions separate from AP health_state (INV-1, INV-3)",
)
async def list_access_point_sessions(
    response: Response,
    ap_id: UUID,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_VIEW))],
    nms_service: Annotated[NmsInventoryService, Depends(get_nms_inventory_service)],
    lifecycle_state: Annotated[SessionLifecycleState | None, Query()] = None,
    observation_state: Annotated[SessionObservationState | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApSessionsPage:
    _set_no_store(response)
    return await nms_service.list_ap_sessions(
        principal,
        ap_id,
        lifecycle_state=lifecycle_state,
        observation_state=observation_state,
        limit=limit,
        offset=offset,
    )


__all__ = [
    "AccessPointCreateRequest",
    "AccessPointRetireRequest",
    "AccessPointUpdateRequest",
    "LocationArchiveRequest",
    "LocationCreateRequest",
    "LocationUpdateRequest",
    "get_nms_inventory_service",
    "router",
]
