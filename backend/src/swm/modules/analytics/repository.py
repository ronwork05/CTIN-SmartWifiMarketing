"""Repositories for analytics_events (idempotent dedupe) and audit_logs (append-only)."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.dml import ReturningInsert

from swm.core.errors import FailClosedError
from swm.core.time import ensure_utc
from swm.db.enums import (
    AnalyticsEventSource,
    AnalyticsEventStatus,
    AnalyticsEventType,
    AuditOutcome,
    SourceChannel,
)
from swm.db.models import AnalyticsEvent, AuditLog
from swm.modules.analytics.schemas import AnalyticsEventRecord, AuditLogRecord


@runtime_checkable
class AnalyticsEventRepository(Protocol):
    """Storage contract for analytics events with (tenant_id, source, source_event_id) dedupe."""

    async def insert_if_absent(
        self, record: AnalyticsEventRecord
    ) -> tuple[AnalyticsEventRecord, bool]:
        """Insert event if dedupe key is absent; return ``(stored_record, inserted)``."""
        ...

    async def get_by_dedupe_key(
        self,
        tenant_id: UUID,
        source: AnalyticsEventSource,
        source_event_id: str,
    ) -> AnalyticsEventRecord | None:
        """Fetch an existing analytics event by its dedupe key, if present."""
        ...


@runtime_checkable
class AuditLogRepository(Protocol):
    """Strictly append-only storage contract for audit logs (no update/delete)."""

    async def append(self, record: AuditLogRecord) -> AuditLogRecord:
        """Append a new masked audit log record."""
        ...

    async def list_entries(
        self,
        tenant_id: UUID,
        *,
        action: str | None = None,
        resource_type: str | None = None,
        outcome: AuditOutcome | None = None,
        correlation_id: str | None = None,
        snapshot_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditLogRecord], int]:
        """Return paginated masked audit log entries strictly scoped to ``tenant_id``."""
        ...


def _orm_to_analytics_record(row: AnalyticsEvent) -> AnalyticsEventRecord:
    return AnalyticsEventRecord(
        event_id=row.event_id,
        tenant_id=row.tenant_id,
        source=AnalyticsEventSource(row.source),
        source_event_id=row.source_event_id,
        event_type=AnalyticsEventType(row.event_type),
        source_channel=SourceChannel(row.source_channel),
        occurred_at=ensure_utc(row.occurred_at),
        received_at=ensure_utc(row.received_at),
        attempt_id=row.attempt_id,
        session_id=row.session_id,
        lead_id=row.lead_id,
        campaign_revision_id=row.campaign_revision_id,
        location_id=row.location_id,
        ap_id=row.ap_id,
        payload=deepcopy(dict(row.payload)),
        status=AnalyticsEventStatus(row.status),
    )


def _orm_to_audit_record(row: AuditLog) -> AuditLogRecord:
    return AuditLogRecord(
        audit_id=row.audit_id,
        tenant_id=row.tenant_id,
        actor_id=row.actor_id,
        action=row.action,
        resource_type=row.resource_type,
        resource_id=row.resource_id,
        outcome=AuditOutcome(row.outcome),
        detail=deepcopy(dict(row.detail)),
        correlation_id=row.correlation_id,
        occurred_at=ensure_utc(row.occurred_at),
    )


class SqlAlchemyAnalyticsEventRepository:
    """PostgreSQL-backed analytics repository using ON CONFLICT DO NOTHING dedupe."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def build_insert_statement(
        self, record: AnalyticsEventRecord
    ) -> ReturningInsert[AnalyticsEvent]:
        """Build PostgreSQL ``INSERT ... ON CONFLICT DO NOTHING RETURNING`` statement."""
        values: dict[str, Any] = {
            "event_id": record.event_id,
            "tenant_id": record.tenant_id,
            "source": record.source.value,
            "source_event_id": record.source_event_id,
            "event_type": record.event_type.value,
            "source_channel": record.source_channel.value,
            "occurred_at": ensure_utc(record.occurred_at),
            "received_at": ensure_utc(record.received_at),
            "attempt_id": record.attempt_id,
            "session_id": record.session_id,
            "lead_id": record.lead_id,
            "campaign_revision_id": record.campaign_revision_id,
            "location_id": record.location_id,
            "ap_id": record.ap_id,
            "payload": deepcopy(record.payload),
            "status": record.status.value,
        }
        return (
            pg_insert(AnalyticsEvent)
            .values(**values)
            .on_conflict_do_nothing(index_elements=["tenant_id", "source", "source_event_id"])
            .returning(AnalyticsEvent)
        )

    def _build_select_by_dedupe_key(
        self,
        tenant_id: UUID,
        source: AnalyticsEventSource,
        source_event_id: str,
    ) -> Select[AnalyticsEvent]:
        return select(AnalyticsEvent).where(
            AnalyticsEvent.tenant_id == tenant_id,
            AnalyticsEvent.source == source.value,
            AnalyticsEvent.source_event_id == source_event_id,
        )

    async def get_by_dedupe_key(
        self,
        tenant_id: UUID,
        source: AnalyticsEventSource,
        source_event_id: str,
    ) -> AnalyticsEventRecord | None:
        """Fetch an existing analytics event by ``(tenant_id, source, source_event_id)``."""
        stmt = self._build_select_by_dedupe_key(tenant_id, source, source_event_id)
        try:
            result = await self._session.execute(stmt)
            row = result.scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while querying analytics event.") from exc
        if row is None:
            return None
        return _orm_to_analytics_record(row)

    async def insert_if_absent(
        self, record: AnalyticsEventRecord
    ) -> tuple[AnalyticsEventRecord, bool]:
        """Atomically insert event or return the existing row on dedupe conflict."""
        insert_stmt = self.build_insert_statement(record)
        try:
            insert_result = await self._session.execute(insert_stmt)
            inserted_row = insert_result.scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while recording analytics event.") from exc
        if inserted_row is not None:
            return _orm_to_analytics_record(inserted_row), True

        existing = await self.get_by_dedupe_key(
            record.tenant_id, record.source, record.source_event_id
        )
        if existing is None:  # pragma: no cover - defensive guard against concurrent delete
            raise FailClosedError(
                "Analytics event conflict detected but existing record could not be loaded."
            )
        return existing, False


class InMemoryAnalyticsEventRepository:
    """In-memory analytics repository for deterministic unit testing."""

    def __init__(self) -> None:
        self._events: dict[tuple[UUID, AnalyticsEventSource, str], AnalyticsEventRecord] = {}

    async def insert_if_absent(
        self, record: AnalyticsEventRecord
    ) -> tuple[AnalyticsEventRecord, bool]:
        """Insert event if dedupe key is absent; return existing record otherwise."""
        key = (record.tenant_id, record.source, record.source_event_id)
        existing = self._events.get(key)
        if existing is not None:
            return existing.model_copy(update={"payload": deepcopy(existing.payload)}), False
        stored = record.model_copy(update={"payload": deepcopy(record.payload)})
        self._events[key] = stored
        return stored.model_copy(update={"payload": deepcopy(stored.payload)}), True

    async def get_by_dedupe_key(
        self,
        tenant_id: UUID,
        source: AnalyticsEventSource,
        source_event_id: str,
    ) -> AnalyticsEventRecord | None:
        """Fetch an existing analytics event by its dedupe key."""
        stored = self._events.get((tenant_id, source, source_event_id))
        if stored is None:
            return None
        return stored.model_copy(update={"payload": deepcopy(stored.payload)})

    def count(self) -> int:
        """Return number of stored unique events."""
        return len(self._events)

    def list_events(self, tenant_id: UUID | None = None) -> tuple[AnalyticsEventRecord, ...]:
        """Return immutable snapshot of stored events, optionally filtered by tenant."""
        items = [
            ev.model_copy(update={"payload": deepcopy(ev.payload)})
            for ev in self._events.values()
            if tenant_id is None or ev.tenant_id == tenant_id
        ]
        return tuple(items)


class SqlAlchemyAuditLogRepository:
    """PostgreSQL-backed append-only repository for ``audit_logs``."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append(self, record: AuditLogRecord) -> AuditLogRecord:
        """Append a new immutable audit log row and flush to the session."""
        row = AuditLog(
            audit_id=record.audit_id,
            tenant_id=record.tenant_id,
            actor_id=record.actor_id,
            action=record.action,
            resource_type=record.resource_type,
            resource_id=record.resource_id,
            outcome=record.outcome.value,
            detail=deepcopy(record.detail),
            correlation_id=record.correlation_id,
            occurred_at=ensure_utc(record.occurred_at),
        )
        try:
            self._session.add(row)
            await self._session.flush()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while recording audit log.") from exc
        return _orm_to_audit_record(row)

    async def list_entries(
        self,
        tenant_id: UUID,
        *,
        action: str | None = None,
        resource_type: str | None = None,
        outcome: AuditOutcome | None = None,
        correlation_id: str | None = None,
        snapshot_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditLogRecord], int]:
        """List immutable audit log rows strictly scoped to ``tenant_id`` (read-only)."""
        conditions = [AuditLog.tenant_id == tenant_id]
        if action:
            conditions.append(AuditLog.action.startswith(action.strip()))
        if resource_type:
            conditions.append(AuditLog.resource_type == resource_type.strip())
        if outcome is not None:
            conditions.append(AuditLog.outcome == outcome.value)
        if correlation_id:
            conditions.append(AuditLog.correlation_id == correlation_id.strip())
        if snapshot_only:
            conditions.append(AuditLog.detail.has_key("snapshot_ref"))
            conditions.append(AuditLog.detail["snapshot_ref"].astext != "")

        count_stmt = select(func.count()).select_from(AuditLog).where(*conditions)
        data_stmt = (
            select(AuditLog)
            .where(*conditions)
            .order_by(AuditLog.occurred_at.desc(), AuditLog.audit_id.desc())
            .limit(limit)
            .offset(offset)
        )
        try:
            total = int(await self._session.scalar(count_stmt) or 0)
            rows = (await self._session.scalars(data_stmt)).all()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while querying audit logs.") from exc
        return [_orm_to_audit_record(row) for row in rows], total


class InMemoryAuditLogRepository:
    """Strictly append-only in-memory audit log repository for unit testing."""

    def __init__(self) -> None:
        self._entries: list[AuditLogRecord] = []

    async def append(self, record: AuditLogRecord) -> AuditLogRecord:
        """Append an immutable audit log entry."""
        stored = record.model_copy(update={"detail": deepcopy(record.detail)})
        self._entries.append(stored)
        return stored.model_copy(update={"detail": deepcopy(stored.detail)})

    def count(self) -> int:
        """Return number of appended audit entries."""
        return len(self._entries)

    async def list_entries(
        self,
        tenant_id: UUID,
        *,
        action: str | None = None,
        resource_type: str | None = None,
        outcome: AuditOutcome | None = None,
        correlation_id: str | None = None,
        snapshot_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditLogRecord], int]:
        """List immutable in-memory audit entries strictly scoped to ``tenant_id``."""
        norm_action = action.strip() if action else None
        norm_resource = resource_type.strip() if resource_type else None
        norm_corr = correlation_id.strip() if correlation_id else None

        matched: list[AuditLogRecord] = []
        for entry in self._entries:
            if entry.tenant_id != tenant_id:
                continue
            if norm_action and not entry.action.startswith(norm_action):
                continue
            if norm_resource and entry.resource_type != norm_resource:
                continue
            if outcome is not None and entry.outcome != outcome:
                continue
            if norm_corr and entry.correlation_id != norm_corr:
                continue
            if snapshot_only:
                snap = entry.detail.get("snapshot_ref")
                if not isinstance(snap, str) or not snap.strip():
                    continue
            matched.append(entry.model_copy(update={"detail": deepcopy(entry.detail)}))

        matched.sort(key=lambda e: (ensure_utc(e.occurred_at), str(e.audit_id)), reverse=True)
        total = len(matched)
        return matched[offset : offset + limit], total
