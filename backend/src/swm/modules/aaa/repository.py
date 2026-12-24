"""Repositories for AAA accounting_events (dedupe) and network_sessions (reconcile)."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from sqlalchemy import Select, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.dml import ReturningInsert, ReturningUpdate

from swm.core.errors import FailClosedError
from swm.core.time import ensure_utc
from swm.db.enums import (
    SESSION_LIFECYCLE_ALLOWED_TRANSITIONS,
    AccountingEventType,
    AccountingMatchStatus,
    SessionLifecycleState,
    SessionObservationState,
    SourceChannel,
)
from swm.db.models import AccessPoint, AccountingEvent, NetworkSession, PortalAttempt
from swm.modules.aaa.errors import SessionConcurrencyError
from swm.modules.aaa.schemas import (
    AccountingEventRecord,
    NetworkSessionRecord,
    SessionReconciliationRecord,
)

__all__ = [
    "AaaRepository",
    "InMemoryAaaRepository",
    "SqlAlchemyAaaRepository",
]

_OPEN_LIFECYCLE_STATES: tuple[str, ...] = (
    SessionLifecycleState.PENDING.value,
    SessionLifecycleState.ACTIVE.value,
)


@runtime_checkable
class AaaRepository(Protocol):
    """Persistence contract for RADIUS accounting ingestion and session reconciliation."""

    async def get_accounting_event_by_source_id(
        self, tenant_id: UUID, source_event_id: str
    ) -> AccountingEventRecord | None: ...

    async def insert_accounting_event_if_absent(
        self, record: AccountingEventRecord
    ) -> tuple[AccountingEventRecord, bool]: ...

    async def get_session_by_id(
        self, tenant_id: UUID, session_id: UUID
    ) -> SessionReconciliationRecord | None: ...

    async def find_sessions_by_external_id(
        self, tenant_id: UUID, external_session_id: str
    ) -> Sequence[SessionReconciliationRecord]: ...

    async def find_session_by_attempt_id(
        self, tenant_id: UUID, attempt_id: UUID
    ) -> SessionReconciliationRecord | None: ...

    async def find_sessions_by_correlation_key(
        self, tenant_id: UUID, correlation_key: str
    ) -> Sequence[SessionReconciliationRecord]: ...

    async def find_open_sessions_by_mac_hashes(
        self,
        tenant_id: UUID,
        client_mac_hash: str,
        *,
        ap_mac_hash: str | None = None,
    ) -> Sequence[SessionReconciliationRecord]: ...

    async def save_session_update(
        self,
        updated: NetworkSessionRecord,
        *,
        expected_row_version: int,
    ) -> NetworkSessionRecord: ...

    async def record_accounting_and_update_session(
        self,
        accounting_record: AccountingEventRecord,
        *,
        updated_session: NetworkSessionRecord | None,
        expected_row_version: int | None,
    ) -> tuple[AccountingEventRecord, bool, NetworkSessionRecord | None]: ...

    async def list_observable_sessions(
        self, *, tenant_id: UUID | None = None
    ) -> Sequence[NetworkSessionRecord]: ...


def _orm_to_accounting_record(row: AccountingEvent) -> AccountingEventRecord:
    return AccountingEventRecord(
        acct_event_id=row.acct_event_id,
        tenant_id=row.tenant_id,
        session_id=row.session_id,
        source_event_id=row.source_event_id,
        type=AccountingEventType(row.type),
        occurred_at=ensure_utc(row.occurred_at),
        received_at=ensure_utc(row.received_at),
        counters=deepcopy(dict(row.counters)),
        match_status=AccountingMatchStatus(row.match_status),
    )


def _orm_to_session_record(row: NetworkSession) -> NetworkSessionRecord:
    return NetworkSessionRecord(
        session_id=row.session_id,
        tenant_id=row.tenant_id,
        attempt_id=row.attempt_id,
        ap_id=row.ap_id,
        external_session_id=row.external_session_id,
        lifecycle_state=SessionLifecycleState(row.lifecycle_state),
        observation_state=SessionObservationState(row.observation_state),
        started_at=ensure_utc(row.started_at) if row.started_at is not None else None,
        ended_at=ensure_utc(row.ended_at) if row.ended_at is not None else None,
        last_observed_at=(
            ensure_utc(row.last_observed_at) if row.last_observed_at is not None else None
        ),
        end_reason=row.end_reason,
        bytes_in=row.bytes_in,
        bytes_out=row.bytes_out,
        location_snapshot=deepcopy(dict(row.location_snapshot)),
        created_at=ensure_utc(row.created_at),
        updated_at=ensure_utc(row.updated_at),
        row_version=row.row_version,
    )


def _orm_to_reconciliation_record(
    session_row: NetworkSession,
    attempt_row: PortalAttempt,
    ap_row: AccessPoint,
) -> SessionReconciliationRecord:
    raw_corr = attempt_row.entry_vendor_context_redacted.get(
        "correlation_key"
    ) or attempt_row.entry_vendor_context_redacted.get("reconciliation_key")
    correlation_key = (
        str(raw_corr).strip() if isinstance(raw_corr, str) and raw_corr.strip() else None
    )
    raw_loc = session_row.location_snapshot.get("location_id")
    location_id: UUID | None = ap_row.location_id
    if location_id is None and isinstance(raw_loc, str):
        try:
            location_id = UUID(raw_loc)
        except ValueError:
            location_id = None
    return SessionReconciliationRecord(
        session=_orm_to_session_record(session_row),
        location_id=location_id,
        campaign_revision_id=attempt_row.campaign_revision_id,
        source_channel=SourceChannel(attempt_row.source_channel),
        correlation_id=attempt_row.correlation_id,
        correlation_key=correlation_key or attempt_row.correlation_id,
        client_mac_hash=attempt_row.client_mac_hash,
        ap_mac_hash=ap_row.ap_mac_hash,
    )


class SqlAlchemyAaaRepository:
    """Async SQLAlchemy implementation backed by PostgreSQL 16."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def build_insert_accounting_event_statement(
        self, record: AccountingEventRecord
    ) -> ReturningInsert[AccountingEvent]:
        """Build PostgreSQL ``INSERT ... ON CONFLICT (tenant_id, source_event_id) DO NOTHING``."""
        values: dict[str, Any] = {
            "acct_event_id": record.acct_event_id,
            "tenant_id": record.tenant_id,
            "session_id": record.session_id,
            "source_event_id": record.source_event_id,
            "type": record.type.value,
            "occurred_at": ensure_utc(record.occurred_at),
            "received_at": ensure_utc(record.received_at),
            "counters": deepcopy(record.counters),
            "match_status": record.match_status.value,
        }
        return (
            pg_insert(AccountingEvent)
            .values(**values)
            .on_conflict_do_nothing(index_elements=["tenant_id", "source_event_id"])
            .returning(AccountingEvent)
        )

    def build_session_update_statement(
        self,
        updated: NetworkSessionRecord,
        *,
        expected_row_version: int,
    ) -> ReturningUpdate[NetworkSession]:
        """Build optimistic-concurrency ``UPDATE network_sessions ... WHERE row_version = :v``."""
        return (
            update(NetworkSession)
            .where(
                NetworkSession.tenant_id == updated.tenant_id,
                NetworkSession.session_id == updated.session_id,
                NetworkSession.row_version == expected_row_version,
            )
            .values(
                external_session_id=updated.external_session_id,
                lifecycle_state=updated.lifecycle_state.value,
                observation_state=updated.observation_state.value,
                started_at=ensure_utc(updated.started_at)
                if updated.started_at is not None
                else None,
                ended_at=ensure_utc(updated.ended_at) if updated.ended_at is not None else None,
                last_observed_at=(
                    ensure_utc(updated.last_observed_at)
                    if updated.last_observed_at is not None
                    else None
                ),
                end_reason=updated.end_reason,
                bytes_in=updated.bytes_in,
                bytes_out=updated.bytes_out,
                updated_at=ensure_utc(updated.updated_at),
                row_version=expected_row_version + 1,
            )
            .returning(NetworkSession)
        )

    @staticmethod
    def _base_reconciliation_select() -> Select[NetworkSession, PortalAttempt, AccessPoint]:
        return (
            select(NetworkSession, PortalAttempt, AccessPoint)
            .join(
                PortalAttempt,
                (NetworkSession.tenant_id == PortalAttempt.tenant_id)
                & (NetworkSession.attempt_id == PortalAttempt.attempt_id),
            )
            .join(
                AccessPoint,
                (NetworkSession.tenant_id == AccessPoint.tenant_id)
                & (NetworkSession.ap_id == AccessPoint.ap_id),
            )
        )

    async def get_accounting_event_by_source_id(
        self, tenant_id: UUID, source_event_id: str
    ) -> AccountingEventRecord | None:
        stmt = select(AccountingEvent).where(
            AccountingEvent.tenant_id == tenant_id,
            AccountingEvent.source_event_id == source_event_id,
        )
        try:
            result = await self._session.execute(stmt)
            row = result.scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while querying accounting event.") from exc
        if row is None:
            return None
        return _orm_to_accounting_record(row)

    async def insert_accounting_event_if_absent(
        self, record: AccountingEventRecord
    ) -> tuple[AccountingEventRecord, bool]:
        stmt = self.build_insert_accounting_event_statement(record)
        try:
            result = await self._session.execute(stmt)
            inserted_row = result.scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while recording accounting event.") from exc
        if inserted_row is not None:
            return _orm_to_accounting_record(inserted_row), True

        existing = await self.get_accounting_event_by_source_id(
            record.tenant_id, record.source_event_id
        )
        if existing is None:  # pragma: no cover - defensive guard against concurrent delete
            raise FailClosedError(
                "Accounting event conflict detected but existing record could not be loaded."
            )
        return existing, False

    async def _fetch_reconciliation_rows(
        self, stmt: Select[NetworkSession, PortalAttempt, AccessPoint]
    ) -> list[SessionReconciliationRecord]:
        try:
            result = await self._session.execute(stmt)
            rows = result.all()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while querying network sessions.") from exc
        return [_orm_to_reconciliation_record(ns, pa, ap) for ns, pa, ap in rows]

    async def get_session_by_id(
        self, tenant_id: UUID, session_id: UUID
    ) -> SessionReconciliationRecord | None:
        stmt = self._base_reconciliation_select().where(
            NetworkSession.tenant_id == tenant_id,
            NetworkSession.session_id == session_id,
        )
        records = await self._fetch_reconciliation_rows(stmt)
        return records[0] if records else None

    async def find_sessions_by_external_id(
        self, tenant_id: UUID, external_session_id: str
    ) -> Sequence[SessionReconciliationRecord]:
        stmt = self._base_reconciliation_select().where(
            NetworkSession.tenant_id == tenant_id,
            NetworkSession.external_session_id == external_session_id,
        )
        return await self._fetch_reconciliation_rows(stmt)

    async def find_session_by_attempt_id(
        self, tenant_id: UUID, attempt_id: UUID
    ) -> SessionReconciliationRecord | None:
        stmt = self._base_reconciliation_select().where(
            NetworkSession.tenant_id == tenant_id,
            NetworkSession.attempt_id == attempt_id,
        )
        records = await self._fetch_reconciliation_rows(stmt)
        return records[0] if records else None

    async def find_sessions_by_correlation_key(
        self, tenant_id: UUID, correlation_key: str
    ) -> Sequence[SessionReconciliationRecord]:
        stmt = self._base_reconciliation_select().where(
            NetworkSession.tenant_id == tenant_id,
            or_(
                PortalAttempt.correlation_id == correlation_key,
                PortalAttempt.entry_vendor_context_redacted["correlation_key"].astext
                == correlation_key,
            ),
        )
        return await self._fetch_reconciliation_rows(stmt)

    async def find_open_sessions_by_mac_hashes(
        self,
        tenant_id: UUID,
        client_mac_hash: str,
        *,
        ap_mac_hash: str | None = None,
    ) -> Sequence[SessionReconciliationRecord]:
        stmt = self._base_reconciliation_select().where(
            NetworkSession.tenant_id == tenant_id,
            NetworkSession.lifecycle_state.in_(_OPEN_LIFECYCLE_STATES),
            PortalAttempt.client_mac_hash == client_mac_hash,
        )
        if ap_mac_hash is not None:
            stmt = stmt.where(AccessPoint.ap_mac_hash == ap_mac_hash)
        return await self._fetch_reconciliation_rows(stmt)

    async def save_session_update(
        self,
        updated: NetworkSessionRecord,
        *,
        expected_row_version: int,
    ) -> NetworkSessionRecord:
        stmt = self.build_session_update_statement(
            updated, expected_row_version=expected_row_version
        )
        try:
            result = await self._session.execute(stmt)
            row = result.scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while updating network session.") from exc
        if row is None:
            raise SessionConcurrencyError(
                f"Session {updated.session_id} missing or row_version mismatch."
            )
        return _orm_to_session_record(row)

    async def record_accounting_and_update_session(
        self,
        accounting_record: AccountingEventRecord,
        *,
        updated_session: NetworkSessionRecord | None,
        expected_row_version: int | None,
    ) -> tuple[AccountingEventRecord, bool, NetworkSessionRecord | None]:
        if updated_session is not None and expected_row_version is None:
            raise ValueError("expected_row_version is required when updated_session is provided.")

        insert_stmt = self.build_insert_accounting_event_statement(accounting_record)
        update_stmt = (
            self.build_session_update_statement(
                updated_session, expected_row_version=expected_row_version
            )
            if updated_session is not None and expected_row_version is not None
            else None
        )

        inserted_row: AccountingEvent | None = None
        session_row: NetworkSession | None = None
        try:
            async with self._session.begin_nested():
                insert_result = await self._session.execute(insert_stmt)
                inserted_row = insert_result.scalar_one_or_none()
                if (
                    inserted_row is not None
                    and update_stmt is not None
                    and updated_session is not None
                ):
                    update_result = await self._session.execute(update_stmt)
                    session_row = update_result.scalar_one_or_none()
                    if session_row is None:
                        raise SessionConcurrencyError(
                            f"Session {updated_session.session_id} missing or row_version mismatch."
                        )
        except SessionConcurrencyError:
            raise
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while recording accounting event and session update."
            ) from exc

        if inserted_row is None:
            existing = await self.get_accounting_event_by_source_id(
                accounting_record.tenant_id, accounting_record.source_event_id
            )
            if existing is None:  # pragma: no cover - defensive guard against concurrent delete
                raise FailClosedError(
                    "Accounting event conflict detected but existing record could not be loaded."
                )
            return existing, False, None

        return (
            _orm_to_accounting_record(inserted_row),
            True,
            _orm_to_session_record(session_row) if session_row is not None else None,
        )

    async def list_observable_sessions(
        self, *, tenant_id: UUID | None = None
    ) -> Sequence[NetworkSessionRecord]:
        stmt = select(NetworkSession).where(
            NetworkSession.lifecycle_state.in_(_OPEN_LIFECYCLE_STATES)
        )
        if tenant_id is not None:
            stmt = stmt.where(NetworkSession.tenant_id == tenant_id)
        try:
            result = await self._session.execute(stmt)
            rows = result.scalars().all()
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while listing observable sessions."
            ) from exc
        return [_orm_to_session_record(row) for row in rows]


class InMemoryAaaRepository:
    """In-memory repository enforcing DB uniqueness, CHECKs, and transition rules for tests."""

    def __init__(self) -> None:
        self._accounting_events: dict[tuple[UUID, str], AccountingEventRecord] = {}
        self._sessions: dict[tuple[UUID, UUID], SessionReconciliationRecord] = {}

    def add_session(self, record: SessionReconciliationRecord) -> None:
        """Seed a session reconciliation bundle for unit tests."""
        key = (record.session.tenant_id, record.session.session_id)
        self._sessions[key] = record.model_copy(
            update={
                "session": record.session.model_copy(
                    update={"location_snapshot": deepcopy(record.session.location_snapshot)}
                )
            }
        )

    def get_session(self, tenant_id: UUID, session_id: UUID) -> NetworkSessionRecord | None:
        """Return current stored ``NetworkSessionRecord`` if present."""
        bundle = self._sessions.get((tenant_id, session_id))
        if bundle is None:
            return None
        return bundle.session.model_copy(
            update={"location_snapshot": deepcopy(bundle.session.location_snapshot)}
        )

    def accounting_event_count(self) -> int:
        """Return number of persisted unique accounting events."""
        return len(self._accounting_events)

    def list_accounting_events(
        self, tenant_id: UUID | None = None
    ) -> tuple[AccountingEventRecord, ...]:
        """Return immutable snapshot of persisted accounting events."""
        return tuple(
            ev.model_copy(update={"counters": deepcopy(ev.counters)})
            for ev in self._accounting_events.values()
            if tenant_id is None or ev.tenant_id == tenant_id
        )

    async def get_accounting_event_by_source_id(
        self, tenant_id: UUID, source_event_id: str
    ) -> AccountingEventRecord | None:
        stored = self._accounting_events.get((tenant_id, source_event_id))
        if stored is None:
            return None
        return stored.model_copy(update={"counters": deepcopy(stored.counters)})

    async def insert_accounting_event_if_absent(
        self, record: AccountingEventRecord
    ) -> tuple[AccountingEventRecord, bool]:
        key = (record.tenant_id, record.source_event_id)
        existing = self._accounting_events.get(key)
        if existing is not None:
            return existing.model_copy(update={"counters": deepcopy(existing.counters)}), False
        stored = record.model_copy(update={"counters": deepcopy(record.counters)})
        self._accounting_events[key] = stored
        return stored.model_copy(update={"counters": deepcopy(stored.counters)}), True

    async def get_session_by_id(
        self, tenant_id: UUID, session_id: UUID
    ) -> SessionReconciliationRecord | None:
        bundle = self._sessions.get((tenant_id, session_id))
        return bundle.model_copy() if bundle is not None else None

    async def find_sessions_by_external_id(
        self, tenant_id: UUID, external_session_id: str
    ) -> Sequence[SessionReconciliationRecord]:
        return [
            bundle.model_copy()
            for bundle in self._sessions.values()
            if bundle.session.tenant_id == tenant_id
            and bundle.session.external_session_id == external_session_id
        ]

    async def find_session_by_attempt_id(
        self, tenant_id: UUID, attempt_id: UUID
    ) -> SessionReconciliationRecord | None:
        for bundle in self._sessions.values():
            if bundle.session.tenant_id == tenant_id and bundle.session.attempt_id == attempt_id:
                return bundle.model_copy()
        return None

    async def find_sessions_by_correlation_key(
        self, tenant_id: UUID, correlation_key: str
    ) -> Sequence[SessionReconciliationRecord]:
        return [
            bundle.model_copy()
            for bundle in self._sessions.values()
            if bundle.session.tenant_id == tenant_id
            and (
                bundle.correlation_key == correlation_key
                or bundle.correlation_id == correlation_key
            )
        ]

    async def find_open_sessions_by_mac_hashes(
        self,
        tenant_id: UUID,
        client_mac_hash: str,
        *,
        ap_mac_hash: str | None = None,
    ) -> Sequence[SessionReconciliationRecord]:
        matches: list[SessionReconciliationRecord] = []
        for bundle in self._sessions.values():
            if bundle.session.tenant_id != tenant_id:
                continue
            if bundle.session.lifecycle_state not in (
                SessionLifecycleState.PENDING,
                SessionLifecycleState.ACTIVE,
            ):
                continue
            if bundle.client_mac_hash != client_mac_hash:
                continue
            if ap_mac_hash is not None and bundle.ap_mac_hash != ap_mac_hash:
                continue
            matches.append(bundle.model_copy())
        return matches

    async def save_session_update(
        self,
        updated: NetworkSessionRecord,
        *,
        expected_row_version: int,
    ) -> NetworkSessionRecord:
        key = (updated.tenant_id, updated.session_id)
        bundle = self._sessions.get(key)
        if bundle is None:
            raise SessionConcurrencyError(f"Session {updated.session_id} not found.")
        current = bundle.session
        if current.row_version != expected_row_version:
            raise SessionConcurrencyError(
                f"Session {updated.session_id} row_version mismatch: "
                f"expected {expected_row_version}, got {current.row_version}."
            )
        if updated.lifecycle_state != current.lifecycle_state:
            allowed = SESSION_LIFECYCLE_ALLOWED_TRANSITIONS[current.lifecycle_state]
            if updated.lifecycle_state not in allowed:
                raise ValueError(
                    f"Illegal session lifecycle transition: "
                    f"{current.lifecycle_state.value} -> {updated.lifecycle_state.value}"
                )
        persisted = updated.model_copy(
            update={
                "row_version": expected_row_version + 1,
                "location_snapshot": deepcopy(updated.location_snapshot),
            }
        )
        self._sessions[key] = bundle.model_copy(update={"session": persisted})
        return persisted.model_copy(
            update={"location_snapshot": deepcopy(persisted.location_snapshot)}
        )

    async def record_accounting_and_update_session(
        self,
        accounting_record: AccountingEventRecord,
        *,
        updated_session: NetworkSessionRecord | None,
        expected_row_version: int | None,
    ) -> tuple[AccountingEventRecord, bool, NetworkSessionRecord | None]:
        if updated_session is not None and expected_row_version is None:
            raise ValueError("expected_row_version is required when updated_session is provided.")

        key = (accounting_record.tenant_id, accounting_record.source_event_id)
        existing = self._accounting_events.get(key)
        if existing is not None:
            return (
                existing.model_copy(update={"counters": deepcopy(existing.counters)}),
                False,
                None,
            )

        persisted_session: NetworkSessionRecord | None = None
        if updated_session is not None and expected_row_version is not None:
            persisted_session = await self.save_session_update(
                updated_session,
                expected_row_version=expected_row_version,
            )

        stored_acct = accounting_record.model_copy(
            update={"counters": deepcopy(accounting_record.counters)}
        )
        self._accounting_events[key] = stored_acct
        return (
            stored_acct.model_copy(update={"counters": deepcopy(stored_acct.counters)}),
            True,
            persisted_session,
        )

    async def list_observable_sessions(
        self, *, tenant_id: UUID | None = None
    ) -> Sequence[NetworkSessionRecord]:
        return [
            bundle.session.model_copy(
                update={"location_snapshot": deepcopy(bundle.session.location_snapshot)}
            )
            for bundle in self._sessions.values()
            if (tenant_id is None or bundle.session.tenant_id == tenant_id)
            and bundle.session.lifecycle_state
            in (SessionLifecycleState.PENDING, SessionLifecycleState.ACTIVE)
        ]
