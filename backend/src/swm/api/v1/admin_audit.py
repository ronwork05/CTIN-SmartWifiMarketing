"""Read-only masked Audit Logs API endpoint (CP2-07, Q5-Default, INV-4)."""

from __future__ import annotations

from collections.abc import Awaitable
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from swm.api.deps import AppRuntime, get_db_session, get_runtime
from swm.api.v1.auth import require_permissions
from swm.core.auth_rbac import AdminPrincipal
from swm.core.errors import FailClosedError
from swm.db.enums import AdminPermission, AuditOutcome
from swm.modules.analytics.pii import mask_audit_detail, scrub_free_text
from swm.modules.analytics.repository import AuditLogRepository, SqlAlchemyAuditLogRepository

router = APIRouter(prefix="/api/v1/admin", tags=["admin-audit"])

_NO_STORE_HEADER_VALUE = "no-store, no-cache, must-revalidate"


class AuditLogEntryView(BaseModel):
    """Sanitized read-only representation of an append-only ``audit_logs`` record."""

    model_config = ConfigDict(frozen=True)

    audit_id: UUID
    tenant_id: UUID | None = None
    actor_id: str
    action: str
    resource_type: str
    resource_id: str | None = None
    outcome: AuditOutcome
    snapshot_ref: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str | None = None
    occurred_at: datetime


class AuditLogPage(BaseModel):
    """Paginated read-only audit log query response."""

    model_config = ConfigDict(frozen=True)

    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
    items: list[AuditLogEntryView]


async def _maybe_await(value: Any) -> Any:
    if isinstance(value, Awaitable):
        return await value
    return value


async def get_audit_log_repository(
    request: Request,
    _runtime: Annotated[AppRuntime, Depends(get_runtime)],
    session: Annotated[AsyncSession | None, Depends(get_db_session)],
) -> AuditLogRepository:
    """Resolve ``AuditLogRepository`` (supports test provider override on ``app.state``)."""
    provider = getattr(request.app.state, "audit_log_repository_provider", None)
    if callable(provider):
        repo: AuditLogRepository = await _maybe_await(provider())
        return repo
    if session is None:
        raise FailClosedError("Database session unavailable under fail-closed policy.")
    return SqlAlchemyAuditLogRepository(session)


@router.get(
    "/audit-logs",
    response_model=AuditLogPage,
    summary="List masked append-only audit log entries for the authenticated tenant",
)
async def list_audit_logs(
    response: Response,
    principal: Annotated[AdminPrincipal, Depends(require_permissions(AdminPermission.AUDIT_VIEW))],
    audit_repo: Annotated[AuditLogRepository, Depends(get_audit_log_repository)],
    action: Annotated[str | None, Query(max_length=128)] = None,
    resource_type: Annotated[str | None, Query(max_length=64)] = None,
    outcome: Annotated[AuditOutcome | None, Query()] = None,
    correlation_id: Annotated[str | None, Query(max_length=128)] = None,
    snapshot_only: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditLogPage:
    response.headers["Cache-Control"] = _NO_STORE_HEADER_VALUE
    records, total = await audit_repo.list_entries(
        principal.tenant_id,
        action=action,
        resource_type=resource_type,
        outcome=outcome,
        correlation_id=correlation_id,
        snapshot_only=snapshot_only,
        limit=limit,
        offset=offset,
    )
    items: list[AuditLogEntryView] = []
    for rec in records:
        masked_detail = mask_audit_detail(rec.detail)
        raw_snap = masked_detail.get("snapshot_ref")
        snapshot_ref = raw_snap.strip() if isinstance(raw_snap, str) and raw_snap.strip() else None
        items.append(
            AuditLogEntryView(
                audit_id=rec.audit_id,
                tenant_id=rec.tenant_id,
                actor_id=scrub_free_text(rec.actor_id),
                action=rec.action,
                resource_type=rec.resource_type,
                resource_id=(
                    scrub_free_text(rec.resource_id) if rec.resource_id is not None else None
                ),
                outcome=rec.outcome,
                snapshot_ref=snapshot_ref,
                detail=masked_detail,
                correlation_id=rec.correlation_id,
                occurred_at=rec.occurred_at,
            )
        )
    return AuditLogPage(total=total, limit=limit, offset=offset, items=items)


__all__ = [
    "AuditLogEntryView",
    "AuditLogPage",
    "get_audit_log_repository",
    "router",
]
