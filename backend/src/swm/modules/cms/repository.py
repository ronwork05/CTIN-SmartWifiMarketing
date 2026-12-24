"""Repository protocol and SQLAlchemy async implementation for CMS."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import Select, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from swm.core.errors import FailClosedError
from swm.db.enums import CampaignRevisionStatus, CampaignStatus
from swm.db.models import Campaign, CampaignRevision
from swm.modules.cms.models import CampaignCandidateRecord


class CampaignRepository(Protocol):
    """Persistence boundary for loading active published campaign candidates."""

    async def list_active_candidates(
        self, tenant_id: uuid.UUID
    ) -> Sequence[CampaignCandidateRecord]: ...


class SqlAlchemyCampaignRepository:
    """Async SQLAlchemy implementation of CampaignRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def build_active_candidates_query(
        tenant_id: uuid.UUID,
    ) -> Select[Campaign, CampaignRevision]:
        """Build tenant-scoped query for ACTIVE campaigns with PUBLISHED active revisions."""
        return (
            select(Campaign, CampaignRevision)
            .join(
                CampaignRevision,
                (Campaign.tenant_id == CampaignRevision.tenant_id)
                & (Campaign.campaign_id == CampaignRevision.campaign_id)
                & (Campaign.active_revision_id == CampaignRevision.revision_id),
            )
            .where(
                Campaign.tenant_id == tenant_id,
                Campaign.status == CampaignStatus.ACTIVE.value,
                CampaignRevision.status == CampaignRevisionStatus.PUBLISHED.value,
            )
            .order_by(
                CampaignRevision.priority.desc(),
                CampaignRevision.activated_at.desc(),
                Campaign.campaign_id.asc(),
            )
        )

    async def list_active_candidates(
        self, tenant_id: uuid.UUID
    ) -> Sequence[CampaignCandidateRecord]:
        stmt = self.build_active_candidates_query(tenant_id)
        try:
            result = await self._session.execute(stmt)
            rows = result.all()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while resolving campaign.") from exc

        return [
            CampaignCandidateRecord(
                tenant_id=campaign.tenant_id,
                campaign_id=campaign.campaign_id,
                campaign_name=campaign.name,
                is_default=campaign.is_default,
                campaign_status=CampaignStatus(campaign.status),
                revision_id=revision.revision_id,
                revision_no=revision.revision_no,
                revision_status=CampaignRevisionStatus(revision.status),
                priority=revision.priority,
                activated_at=revision.activated_at,
                portal_flow_config=dict(revision.portal_flow_config),
                policy_config=dict(revision.policy_config),
                schedule_config=dict(revision.schedule_config),
                target_scope_json=dict(revision.target_scope_json),
            )
            for campaign, revision in rows
        ]


__all__ = [
    "CampaignRepository",
    "SqlAlchemyCampaignRepository",
]
