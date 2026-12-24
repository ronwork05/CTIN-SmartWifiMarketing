"""Append-only AuditLogger with automatic masking of secrets and PII (INV-4, 05 §2.6)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from swm.core.logging import get_correlation_id
from swm.core.time import ensure_utc, utc_now
from swm.db.enums import AuditOutcome
from swm.modules.analytics.pii import mask_audit_detail, scrub_free_text
from swm.modules.analytics.repository import (
    AuditLogRepository,
    SqlAlchemyAuditLogRepository,
)
from swm.modules.analytics.schemas import AuditLogInput, AuditLogRecord

_logger = logging.getLogger("swm.modules.analytics.audit")


class AuditLogger:
    """Append-only audit trail writer that masks sensitive fields before persistence."""

    def __init__(
        self,
        repository: AuditLogRepository,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._repository = repository
        self._clock = clock

    @classmethod
    def from_session(
        cls,
        session: AsyncSession,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> AuditLogger:
        """Construct AuditLogger backed by a SQLAlchemy AsyncSession."""
        return cls(SqlAlchemyAuditLogRepository(session), clock=clock)

    async def record(self, entry: AuditLogInput) -> AuditLogRecord:
        """Mask sensitive details and append an immutable audit log record."""
        occurred_at = (
            ensure_utc(entry.occurred_at)
            if entry.occurred_at is not None
            else ensure_utc(self._clock())
        )
        correlation_id = (
            entry.correlation_id if entry.correlation_id is not None else get_correlation_id()
        )
        safe_actor_id = scrub_free_text(entry.actor_id)
        safe_resource_id = (
            scrub_free_text(entry.resource_id) if entry.resource_id is not None else None
        )
        masked_detail = mask_audit_detail(entry.detail)

        candidate = AuditLogRecord(
            audit_id=uuid.uuid4(),
            tenant_id=entry.tenant_id,
            actor_id=safe_actor_id,
            action=entry.action,
            resource_type=entry.resource_type,
            resource_id=safe_resource_id,
            outcome=entry.outcome,
            detail=masked_detail,
            correlation_id=correlation_id,
            occurred_at=occurred_at,
        )
        stored = await self._repository.append(candidate)

        _logger.info(
            "Audit event recorded",
            extra={
                "audit_id": str(stored.audit_id),
                "tenant_id": str(stored.tenant_id) if stored.tenant_id is not None else None,
                "action": stored.action,
                "resource_type": stored.resource_type,
                "outcome": stored.outcome.value,
                "correlation_id": stored.correlation_id,
            },
        )
        return stored

    async def log(
        self,
        *,
        actor_id: str,
        action: str,
        resource_type: str,
        outcome: AuditOutcome,
        tenant_id: UUID | None = None,
        resource_id: str | None = None,
        detail: Mapping[str, Any] | None = None,
        correlation_id: str | None = None,
        occurred_at: datetime | None = None,
    ) -> AuditLogRecord:
        """Convenience wrapper building ``AuditLogInput`` and appending it."""
        entry = AuditLogInput(
            tenant_id=tenant_id,
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            detail=dict(detail) if detail is not None else {},
            correlation_id=correlation_id,
            occurred_at=occurred_at,
        )
        return await self.record(entry)
