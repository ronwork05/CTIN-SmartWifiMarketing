"""Persistence repositories for CMS admin redirect revisions and dual allowlists (CP2-07)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from swm.core.errors import ConflictError, FailClosedError, NotFoundError
from swm.core.time import ensure_utc
from swm.db.enums import (
    ApStatus,
    AuditOutcome,
    CampaignRevisionStatus,
    CampaignStatus,
)
from swm.db.models import AccessPoint, AuditLog, Campaign, CampaignRevision
from swm.modules.cms.admin_models import CampaignRecordData, CampaignRevisionRecordData

REDIRECT_ALLOWLIST_AUDIT_ACTION = "cms.redirect_allowlist.update"


def _orm_to_campaign(row: Campaign) -> CampaignRecordData:
    return CampaignRecordData(
        campaign_id=row.campaign_id,
        tenant_id=row.tenant_id,
        name=row.name,
        is_default=row.is_default,
        status=CampaignStatus(row.status),
        active_revision_id=row.active_revision_id,
        kpi_target_json=deepcopy(dict(row.kpi_target_json)),
        created_at=ensure_utc(row.created_at),
        updated_at=ensure_utc(row.updated_at),
        row_version=row.row_version,
    )


def _orm_to_revision(row: CampaignRevision) -> CampaignRevisionRecordData:
    return CampaignRevisionRecordData(
        revision_id=row.revision_id,
        tenant_id=row.tenant_id,
        campaign_id=row.campaign_id,
        revision_no=row.revision_no,
        portal_flow_config=deepcopy(dict(row.portal_flow_config)),
        policy_config=deepcopy(dict(row.policy_config)),
        schedule_config=deepcopy(dict(row.schedule_config)),
        target_scope_json=deepcopy(dict(row.target_scope_json)),
        priority=row.priority,
        activated_at=ensure_utc(row.activated_at) if row.activated_at is not None else None,
        status=CampaignRevisionStatus(row.status),
        created_at=ensure_utc(row.created_at),
    )


class CmsAdminRepository(Protocol):
    """Data-access contract for immutable redirect revision publishing and dual allowlists."""

    async def list_campaigns_with_active_revision(
        self, tenant_id: UUID
    ) -> Sequence[tuple[CampaignRecordData, CampaignRevisionRecordData | None]]: ...

    async def get_campaign_with_active_revision(
        self, tenant_id: UUID, campaign_id: UUID
    ) -> tuple[CampaignRecordData, CampaignRevisionRecordData | None] | None: ...

    async def list_campaign_revisions(
        self, tenant_id: UUID, campaign_id: UUID
    ) -> Sequence[CampaignRevisionRecordData]: ...

    async def publish_redirect_revision(
        self,
        tenant_id: UUID,
        campaign_id: UUID,
        *,
        expected_row_version: int,
        new_revision: CampaignRevisionRecordData,
        updated_at: datetime,
    ) -> tuple[CampaignRecordData, CampaignRevisionRecordData]: ...

    async def get_latest_redirect_allowlist(
        self, tenant_id: UUID
    ) -> tuple[tuple[str, ...], datetime] | None: ...

    async def list_tenant_grant_hosts(self, tenant_id: UUID) -> tuple[str, ...]: ...


class SqlAlchemyCmsAdminRepository:
    """Async PostgreSQL 16 implementation ensuring immutable revisions and atomic CAS updates."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_campaigns_with_active_revision(
        self, tenant_id: UUID
    ) -> Sequence[tuple[CampaignRecordData, CampaignRevisionRecordData | None]]:
        stmt = (
            select(Campaign, CampaignRevision)
            .outerjoin(
                CampaignRevision,
                (Campaign.tenant_id == CampaignRevision.tenant_id)
                & (Campaign.campaign_id == CampaignRevision.campaign_id)
                & (Campaign.active_revision_id == CampaignRevision.revision_id),
            )
            .where(Campaign.tenant_id == tenant_id)
            .order_by(Campaign.is_default.desc(), Campaign.name.asc())
        )
        try:
            rows = (await self._session.execute(stmt)).all()
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while listing campaigns.", rollback_required=True
            ) from exc
        return [
            (_orm_to_campaign(c), _orm_to_revision(r) if r is not None else None) for c, r in rows
        ]

    async def get_campaign_with_active_revision(
        self, tenant_id: UUID, campaign_id: UUID
    ) -> tuple[CampaignRecordData, CampaignRevisionRecordData | None] | None:
        stmt = (
            select(Campaign, CampaignRevision)
            .outerjoin(
                CampaignRevision,
                (Campaign.tenant_id == CampaignRevision.tenant_id)
                & (Campaign.campaign_id == CampaignRevision.campaign_id)
                & (Campaign.active_revision_id == CampaignRevision.revision_id),
            )
            .where(
                Campaign.tenant_id == tenant_id,
                Campaign.campaign_id == campaign_id,
            )
        )
        try:
            row = (await self._session.execute(stmt)).one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while fetching campaign.", rollback_required=True
            ) from exc
        if row is None:
            return None
        c, r = row
        return _orm_to_campaign(c), (_orm_to_revision(r) if r is not None else None)

    async def list_campaign_revisions(
        self, tenant_id: UUID, campaign_id: UUID
    ) -> Sequence[CampaignRevisionRecordData]:
        stmt = (
            select(CampaignRevision)
            .where(
                CampaignRevision.tenant_id == tenant_id,
                CampaignRevision.campaign_id == campaign_id,
            )
            .order_by(CampaignRevision.revision_no.desc(), CampaignRevision.created_at.desc())
        )
        try:
            rows = (await self._session.scalars(stmt)).all()
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while listing campaign revisions.", rollback_required=True
            ) from exc
        return [_orm_to_revision(row) for row in rows]

    async def publish_redirect_revision(
        self,
        tenant_id: UUID,
        campaign_id: UUID,
        *,
        expected_row_version: int,
        new_revision: CampaignRevisionRecordData,
        updated_at: datetime,
    ) -> tuple[CampaignRecordData, CampaignRevisionRecordData]:
        ts = ensure_utc(updated_at)
        try:
            async with self._session.begin_nested():
                max_rev_stmt = select(func.max(CampaignRevision.revision_no)).where(
                    CampaignRevision.tenant_id == tenant_id,
                    CampaignRevision.campaign_id == campaign_id,
                )
                current_max = int(await self._session.scalar(max_rev_stmt) or 0)
                next_rev_no = current_max + 1

                rev_row = CampaignRevision(
                    revision_id=new_revision.revision_id,
                    tenant_id=tenant_id,
                    campaign_id=campaign_id,
                    revision_no=next_rev_no,
                    portal_flow_config=deepcopy(new_revision.portal_flow_config),
                    policy_config=deepcopy(new_revision.policy_config),
                    schedule_config=deepcopy(new_revision.schedule_config),
                    target_scope_json=deepcopy(new_revision.target_scope_json),
                    priority=new_revision.priority,
                    activated_at=ts,
                    status=CampaignRevisionStatus.PUBLISHED.value,
                    created_at=ts,
                )
                self._session.add(rev_row)
                await self._session.flush()

                upd_stmt = (
                    update(Campaign)
                    .where(
                        Campaign.tenant_id == tenant_id,
                        Campaign.campaign_id == campaign_id,
                        Campaign.row_version == expected_row_version,
                    )
                    .values(
                        active_revision_id=rev_row.revision_id,
                        updated_at=ts,
                        row_version=expected_row_version + 1,
                    )
                    .returning(Campaign)
                )
                camp_row = (await self._session.execute(upd_stmt)).scalar_one_or_none()
                if camp_row is None:
                    exists_stmt = select(Campaign.campaign_id).where(
                        Campaign.tenant_id == tenant_id,
                        Campaign.campaign_id == campaign_id,
                    )
                    exists = await self._session.scalar(exists_stmt)
                    if exists is not None:
                        raise ConflictError(
                            "Campaign was modified concurrently; refresh and retry with "
                            "the latest row_version.",
                            rollback_required=True,
                        )
                    raise NotFoundError("Campaign not found.", rollback_required=True)
                await self._session.refresh(rev_row)
        except (ConflictError, NotFoundError):
            raise
        except IntegrityError as exc:
            raise ConflictError(
                "Campaign revision could not be published due to a version conflict.",
                rollback_required=True,
            ) from exc
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while publishing redirect revision.", rollback_required=True
            ) from exc

        return _orm_to_campaign(camp_row), _orm_to_revision(rev_row)

    async def get_latest_redirect_allowlist(
        self, tenant_id: UUID
    ) -> tuple[tuple[str, ...], datetime] | None:
        stmt = (
            select(AuditLog.detail, AuditLog.occurred_at)
            .where(
                AuditLog.tenant_id == tenant_id,
                AuditLog.action == REDIRECT_ALLOWLIST_AUDIT_ACTION,
                AuditLog.outcome == AuditOutcome.SUCCESS.value,
            )
            .order_by(AuditLog.occurred_at.desc(), AuditLog.audit_id.desc())
            .limit(1)
        )
        try:
            row = (await self._session.execute(stmt)).one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while reading redirect allowlist.", rollback_required=True
            ) from exc
        if row is None:
            return None
        detail, occurred_at = row
        if not isinstance(detail, Mapping):
            return None
        raw_hosts = detail.get("allowed_redirect_hosts")
        if not isinstance(raw_hosts, list | tuple):
            return None
        hosts = tuple(str(h).strip().lower() for h in raw_hosts if isinstance(h, str) and h.strip())
        if not hosts:
            return None
        return hosts, ensure_utc(occurred_at)

    async def list_tenant_grant_hosts(self, tenant_id: UUID) -> tuple[str, ...]:
        stmt = select(AccessPoint.allowed_grant_hosts_json).where(
            AccessPoint.tenant_id == tenant_id,
            AccessPoint.status != ApStatus.RETIRED.value,
        )
        try:
            rows = (await self._session.scalars(stmt)).all()
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while checking grant host allowlist.", rollback_required=True
            ) from exc
        hosts: set[str] = set()
        for raw_list in rows:
            if isinstance(raw_list, list | tuple):
                for item in raw_list:
                    if isinstance(item, str) and item.strip():
                        hosts.add(item.strip().lower())
        return tuple(sorted(hosts))


class InMemoryCmsAdminRepository:
    """In-memory test double mirroring PostgreSQL immutability and optimistic locking."""

    def __init__(
        self,
        *,
        campaigns: Sequence[CampaignRecordData] = (),
        revisions: Sequence[CampaignRevisionRecordData] = (),
        redirect_allowlists: Mapping[UUID, tuple[tuple[str, ...], datetime]] | None = None,
        grant_hosts_by_tenant: Mapping[UUID, Sequence[str]] | None = None,
        grant_hosts_provider: object | None = None,
    ) -> None:
        self._campaigns: dict[UUID, CampaignRecordData] = {c.campaign_id: c for c in campaigns}
        self._revisions: dict[UUID, CampaignRevisionRecordData] = {
            r.revision_id: r for r in revisions
        }
        self._redirect_allowlists: dict[UUID, tuple[tuple[str, ...], datetime]] = (
            dict(redirect_allowlists) if redirect_allowlists is not None else {}
        )
        self._grant_hosts: dict[UUID, tuple[str, ...]] = {
            tid: tuple(sorted({h.strip().lower() for h in hs if h.strip()}))
            for tid, hs in (grant_hosts_by_tenant or {}).items()
        }
        self._grant_hosts_provider = grant_hosts_provider

    def set_redirect_allowlist(
        self, tenant_id: UUID, hosts: Sequence[str], updated_at: datetime
    ) -> None:
        """Persist latest tenant redirect allowlist override in memory."""
        self._redirect_allowlists[tenant_id] = (
            tuple(h.strip().lower() for h in hosts if h.strip()),
            ensure_utc(updated_at),
        )

    def set_tenant_grant_hosts(self, tenant_id: UUID, hosts: Sequence[str]) -> None:
        """Update known Auth Grant hosts for a tenant in unit tests."""
        self._grant_hosts[tenant_id] = tuple(
            sorted({h.strip().lower() for h in hosts if h.strip()})
        )

    async def list_campaigns_with_active_revision(
        self, tenant_id: UUID
    ) -> Sequence[tuple[CampaignRecordData, CampaignRevisionRecordData | None]]:
        items = [c for c in self._campaigns.values() if c.tenant_id == tenant_id]
        items.sort(key=lambda c: (not c.is_default, c.name))
        return [
            (
                c,
                self._revisions.get(c.active_revision_id)
                if c.active_revision_id is not None
                else None,
            )
            for c in items
        ]

    async def get_campaign_with_active_revision(
        self, tenant_id: UUID, campaign_id: UUID
    ) -> tuple[CampaignRecordData, CampaignRevisionRecordData | None] | None:
        camp = self._campaigns.get(campaign_id)
        if camp is None or camp.tenant_id != tenant_id:
            return None
        rev = (
            self._revisions.get(camp.active_revision_id)
            if camp.active_revision_id is not None
            else None
        )
        return camp, rev

    async def list_campaign_revisions(
        self, tenant_id: UUID, campaign_id: UUID
    ) -> Sequence[CampaignRevisionRecordData]:
        items = [
            r
            for r in self._revisions.values()
            if r.tenant_id == tenant_id and r.campaign_id == campaign_id
        ]
        items.sort(key=lambda r: (r.revision_no, ensure_utc(r.created_at)), reverse=True)
        return items

    async def publish_redirect_revision(
        self,
        tenant_id: UUID,
        campaign_id: UUID,
        *,
        expected_row_version: int,
        new_revision: CampaignRevisionRecordData,
        updated_at: datetime,
    ) -> tuple[CampaignRecordData, CampaignRevisionRecordData]:
        current = self._campaigns.get(campaign_id)
        if current is None or current.tenant_id != tenant_id:
            raise NotFoundError("Campaign not found.")
        if current.row_version != expected_row_version:
            raise ConflictError(
                "Campaign was modified concurrently; refresh and retry with the latest row_version."
            )
        ts = ensure_utc(updated_at)
        existing_nos = [
            r.revision_no
            for r in self._revisions.values()
            if r.tenant_id == tenant_id and r.campaign_id == campaign_id
        ]
        next_rev_no = (max(existing_nos) if existing_nos else 0) + 1
        stored_rev = new_revision.model_copy(
            update={
                "tenant_id": tenant_id,
                "campaign_id": campaign_id,
                "revision_no": next_rev_no,
                "status": CampaignRevisionStatus.PUBLISHED,
                "activated_at": ts,
                "created_at": ts,
                "portal_flow_config": deepcopy(new_revision.portal_flow_config),
                "policy_config": deepcopy(new_revision.policy_config),
                "schedule_config": deepcopy(new_revision.schedule_config),
                "target_scope_json": deepcopy(new_revision.target_scope_json),
            }
        )
        updated_camp = current.model_copy(
            update={
                "active_revision_id": stored_rev.revision_id,
                "updated_at": ts,
                "row_version": expected_row_version + 1,
            }
        )
        self._revisions[stored_rev.revision_id] = stored_rev
        self._campaigns[campaign_id] = updated_camp
        return updated_camp, stored_rev

    async def get_latest_redirect_allowlist(
        self, tenant_id: UUID
    ) -> tuple[tuple[str, ...], datetime] | None:
        return self._redirect_allowlists.get(tenant_id)

    async def list_tenant_grant_hosts(self, tenant_id: UUID) -> tuple[str, ...]:
        if callable(self._grant_hosts_provider):
            res = self._grant_hosts_provider(tenant_id)
            if hasattr(res, "__await__"):
                res = await res
            return tuple(sorted({str(h).strip().lower() for h in res if str(h).strip()}))
        return self._grant_hosts.get(tenant_id, ())


__all__ = [
    "REDIRECT_ALLOWLIST_AUDIT_ACTION",
    "CmsAdminRepository",
    "InMemoryCmsAdminRepository",
    "SqlAlchemyCmsAdminRepository",
]
