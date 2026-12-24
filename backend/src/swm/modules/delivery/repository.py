"""Persistence contracts and implementations for delivery (SDD §2.1–2.2; INV-1, INV-2)."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.dml import ReturningUpdate

from swm.core.errors import FailClosedError
from swm.core.security import constant_time_equals
from swm.core.time import ensure_utc
from swm.db.enums import (
    PortalAttemptStatus,
    SessionLifecycleState,
    SessionObservationState,
    SourceChannel,
)
from swm.db.models import NetworkSession, PortalAttempt
from swm.modules.delivery.errors import InvalidStateTransitionError
from swm.modules.delivery.models import (
    AtomicAttemptUpdateResult,
    NetworkSessionRecord,
    PortalAttemptRecord,
)
from swm.modules.delivery.state_machine import (
    ERRORABLE_ATTEMPT_STATUSES,
    EXPIRABLE_ATTEMPT_STATUSES,
    assert_transition,
)


@runtime_checkable
class DeliveryRepository(Protocol):
    """Persistence boundary for ``portal_attempts`` and ``network_sessions``."""

    async def create_attempt(self, record: PortalAttemptRecord) -> PortalAttemptRecord:
        """Persist a new portal attempt (must start in ``INIT``)."""
        ...

    async def get_attempt(self, attempt_id: UUID) -> PortalAttemptRecord | None:
        """Fetch a portal attempt by primary key, if present."""
        ...

    async def get_session_by_attempt_id(self, attempt_id: UUID) -> NetworkSessionRecord | None:
        """Fetch the network session linked to ``attempt_id``, if present."""
        ...

    async def transition_status(
        self,
        attempt_id: UUID,
        tenant_id: UUID,
        expected_status: PortalAttemptStatus,
        new_status: PortalAttemptStatus,
    ) -> AtomicAttemptUpdateResult:
        """Conditionally transition ``expected_status -> new_status``."""
        ...

    async def atomic_transition_to_consented(
        self,
        attempt_id: UUID,
        token_hash: str,
        now: datetime,
    ) -> AtomicAttemptUpdateResult:
        """Atomically transition ``RENDERED -> CONSENTED`` iff token matches & not expired."""
        ...

    async def atomic_transition_to_declined(
        self,
        attempt_id: UUID,
        token_hash: str,
        now: datetime,
    ) -> AtomicAttemptUpdateResult:
        """Atomically transition ``RENDERED -> DECLINED`` iff token matches & not expired."""
        ...

    async def atomic_mark_expired(
        self,
        attempt_id: UUID,
        now: datetime,
    ) -> AtomicAttemptUpdateResult:
        """Atomically transition ``INIT/RENDERED -> EXPIRED`` when ``expires_at <= now``."""
        ...

    async def mark_error(
        self,
        attempt_id: UUID,
        tenant_id: UUID,
    ) -> AtomicAttemptUpdateResult:
        """Transition an errorable attempt (``INIT/RENDERED/CONSENTED``) to ``ERROR``."""
        ...

    async def initiate_grant_and_create_pending_session(
        self,
        attempt_id: UUID,
        tenant_id: UUID,
        grant_initiated_at: datetime,
        session_record: NetworkSessionRecord,
    ) -> tuple[PortalAttemptRecord, NetworkSessionRecord]:
        """Atomically set ``GRANT_INITIATED`` and insert a ``PENDING`` session (INV-1)."""
        ...


def _orm_to_attempt_record(row: PortalAttempt) -> PortalAttemptRecord:
    return PortalAttemptRecord(
        attempt_id=row.attempt_id,
        tenant_id=row.tenant_id,
        ap_id=row.ap_id,
        campaign_revision_id=row.campaign_revision_id,
        token_hash=row.token_hash,
        status=PortalAttemptStatus(row.status),
        client_mac_hash=row.client_mac_hash,
        client_ip_hash=row.client_ip_hash,
        entry_vendor_context_redacted=deepcopy(dict(row.entry_vendor_context_redacted)),
        expires_at=ensure_utc(row.expires_at),
        correlation_id=row.correlation_id,
        source_channel=SourceChannel(row.source_channel),
        created_at=ensure_utc(row.created_at),
        consented_at=ensure_utc(row.consented_at) if row.consented_at is not None else None,
        grant_initiated_at=(
            ensure_utc(row.grant_initiated_at) if row.grant_initiated_at is not None else None
        ),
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


def _assert_pending_session_invariant(session_record: NetworkSessionRecord) -> None:
    if session_record.lifecycle_state != SessionLifecycleState.PENDING:
        raise FailClosedError(
            "INV-1 violation: network_sessions created at GRANT_INITIATED must be PENDING."
        )
    if session_record.started_at is not None or session_record.ended_at is not None:
        raise FailClosedError("INV-1 violation: PENDING session must not have timestamps.")


class SqlAlchemyDeliveryRepository:
    """Async PostgreSQL repository enforcing atomic conditional updates and INV-1/INV-2."""

    def __init__(self, session: AsyncSession, *, use_db_clock: bool = True) -> None:
        self._session = session
        self._use_db_clock = use_db_clock

    @staticmethod
    def build_get_attempt_query(attempt_id: UUID) -> Select[PortalAttempt]:
        return select(PortalAttempt).where(PortalAttempt.attempt_id == attempt_id)

    @staticmethod
    def build_get_session_query(attempt_id: UUID) -> Select[NetworkSession]:
        return select(NetworkSession).where(NetworkSession.attempt_id == attempt_id)

    @staticmethod
    def build_transition_status_update(
        attempt_id: UUID,
        tenant_id: UUID,
        expected_status: PortalAttemptStatus,
        new_status: PortalAttemptStatus,
    ) -> ReturningUpdate[PortalAttempt]:
        assert_transition(expected_status, new_status)
        return (
            update(PortalAttempt)
            .where(
                PortalAttempt.attempt_id == attempt_id,
                PortalAttempt.tenant_id == tenant_id,
                PortalAttempt.status == expected_status.value,
            )
            .values(status=new_status.value)
            .returning(PortalAttempt)
        )

    @staticmethod
    def build_atomic_consent_update(
        attempt_id: UUID,
        token_hash: str,
        *,
        now: datetime | None = None,
    ) -> ReturningUpdate[PortalAttempt]:
        """Build SDD §2.1 atomic UPDATE: WHERE status='RENDERED' AND expires_at > now."""
        now_expr: Any = func.now() if now is None else ensure_utc(now)
        return (
            update(PortalAttempt)
            .where(
                PortalAttempt.attempt_id == attempt_id,
                PortalAttempt.token_hash == token_hash,
                PortalAttempt.status == PortalAttemptStatus.RENDERED.value,
                PortalAttempt.expires_at > now_expr,
            )
            .values(
                status=PortalAttemptStatus.CONSENTED.value,
                consented_at=now_expr,
            )
            .returning(PortalAttempt)
        )

    @staticmethod
    def build_atomic_decline_update(
        attempt_id: UUID,
        token_hash: str,
        *,
        now: datetime | None = None,
    ) -> ReturningUpdate[PortalAttempt]:
        """Build atomic anti-replay decline UPDATE: WHERE status='RENDERED' AND expires_at > now."""
        now_expr: Any = func.now() if now is None else ensure_utc(now)
        return (
            update(PortalAttempt)
            .where(
                PortalAttempt.attempt_id == attempt_id,
                PortalAttempt.token_hash == token_hash,
                PortalAttempt.status == PortalAttemptStatus.RENDERED.value,
                PortalAttempt.expires_at > now_expr,
            )
            .values(status=PortalAttemptStatus.DECLINED.value)
            .returning(PortalAttempt)
        )

    @staticmethod
    def build_atomic_expire_update(
        attempt_id: UUID,
        *,
        now: datetime | None = None,
    ) -> ReturningUpdate[PortalAttempt]:
        """Build atomic TTL expiration UPDATE for INIT/RENDERED attempts."""
        now_expr: Any = func.now() if now is None else ensure_utc(now)
        expirable = [s.value for s in sorted(EXPIRABLE_ATTEMPT_STATUSES, key=lambda s: s.value)]
        return (
            update(PortalAttempt)
            .where(
                PortalAttempt.attempt_id == attempt_id,
                PortalAttempt.status.in_(expirable),
                PortalAttempt.expires_at <= now_expr,
            )
            .values(status=PortalAttemptStatus.EXPIRED.value)
            .returning(PortalAttempt)
        )

    @staticmethod
    def build_mark_error_update(
        attempt_id: UUID,
        tenant_id: UUID,
    ) -> ReturningUpdate[PortalAttempt]:
        errorable = [s.value for s in sorted(ERRORABLE_ATTEMPT_STATUSES, key=lambda s: s.value)]
        return (
            update(PortalAttempt)
            .where(
                PortalAttempt.attempt_id == attempt_id,
                PortalAttempt.tenant_id == tenant_id,
                PortalAttempt.status.in_(errorable),
            )
            .values(status=PortalAttemptStatus.ERROR.value)
            .returning(PortalAttempt)
        )

    @staticmethod
    def build_grant_initiated_update(
        attempt_id: UUID,
        tenant_id: UUID,
        *,
        grant_initiated_at: datetime | None = None,
    ) -> ReturningUpdate[PortalAttempt]:
        ts_expr: Any = func.now() if grant_initiated_at is None else ensure_utc(grant_initiated_at)
        return (
            update(PortalAttempt)
            .where(
                PortalAttempt.attempt_id == attempt_id,
                PortalAttempt.tenant_id == tenant_id,
                PortalAttempt.status == PortalAttemptStatus.CONSENTED.value,
            )
            .values(
                status=PortalAttemptStatus.GRANT_INITIATED.value,
                grant_initiated_at=ts_expr,
            )
            .returning(PortalAttempt)
        )

    async def create_attempt(self, record: PortalAttemptRecord) -> PortalAttemptRecord:
        if record.status != PortalAttemptStatus.INIT:
            raise InvalidStateTransitionError("New portal attempt must start in INIT status.")
        row = PortalAttempt(
            attempt_id=record.attempt_id,
            tenant_id=record.tenant_id,
            ap_id=record.ap_id,
            campaign_revision_id=record.campaign_revision_id,
            token_hash=record.token_hash,
            status=record.status.value,
            client_mac_hash=record.client_mac_hash,
            client_ip_hash=record.client_ip_hash,
            entry_vendor_context_redacted=deepcopy(record.entry_vendor_context_redacted),
            expires_at=ensure_utc(record.expires_at),
            correlation_id=record.correlation_id,
            source_channel=record.source_channel.value,
            created_at=ensure_utc(record.created_at),
            consented_at=record.consented_at,
            grant_initiated_at=record.grant_initiated_at,
        )
        try:
            self._session.add(row)
            await self._session.flush()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while creating portal attempt.") from exc
        return _orm_to_attempt_record(row)

    async def get_attempt(self, attempt_id: UUID) -> PortalAttemptRecord | None:
        stmt = self.build_get_attempt_query(attempt_id)
        try:
            row = (await self._session.execute(stmt)).scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while loading portal attempt.") from exc
        return _orm_to_attempt_record(row) if row is not None else None

    async def get_session_by_attempt_id(self, attempt_id: UUID) -> NetworkSessionRecord | None:
        stmt = self.build_get_session_query(attempt_id)
        try:
            row = (await self._session.execute(stmt)).scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while loading network session.") from exc
        return _orm_to_session_record(row) if row is not None else None

    async def _execute_returning_attempt(
        self,
        stmt: ReturningUpdate[PortalAttempt],
        *,
        error_msg: str,
    ) -> AtomicAttemptUpdateResult:
        try:
            row = (await self._session.execute(stmt)).scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError(error_msg) from exc
        if row is None:
            return AtomicAttemptUpdateResult(rowcount=0, attempt=None)
        return AtomicAttemptUpdateResult(rowcount=1, attempt=_orm_to_attempt_record(row))

    async def transition_status(
        self,
        attempt_id: UUID,
        tenant_id: UUID,
        expected_status: PortalAttemptStatus,
        new_status: PortalAttemptStatus,
    ) -> AtomicAttemptUpdateResult:
        stmt = self.build_transition_status_update(
            attempt_id, tenant_id, expected_status, new_status
        )
        return await self._execute_returning_attempt(
            stmt, error_msg="Database unavailable while updating portal attempt status."
        )

    async def atomic_transition_to_consented(
        self,
        attempt_id: UUID,
        token_hash: str,
        now: datetime,
    ) -> AtomicAttemptUpdateResult:
        stmt = self.build_atomic_consent_update(
            attempt_id,
            token_hash,
            now=None if self._use_db_clock else ensure_utc(now),
        )
        return await self._execute_returning_attempt(
            stmt, error_msg="Database unavailable during atomic consent update."
        )

    async def atomic_transition_to_declined(
        self,
        attempt_id: UUID,
        token_hash: str,
        now: datetime,
    ) -> AtomicAttemptUpdateResult:
        stmt = self.build_atomic_decline_update(
            attempt_id,
            token_hash,
            now=None if self._use_db_clock else ensure_utc(now),
        )
        return await self._execute_returning_attempt(
            stmt, error_msg="Database unavailable during atomic decline update."
        )

    async def atomic_mark_expired(
        self,
        attempt_id: UUID,
        now: datetime,
    ) -> AtomicAttemptUpdateResult:
        stmt = self.build_atomic_expire_update(
            attempt_id,
            now=None if self._use_db_clock else ensure_utc(now),
        )
        return await self._execute_returning_attempt(
            stmt, error_msg="Database unavailable while expiring portal attempt."
        )

    async def mark_error(
        self,
        attempt_id: UUID,
        tenant_id: UUID,
    ) -> AtomicAttemptUpdateResult:
        stmt = self.build_mark_error_update(attempt_id, tenant_id)
        return await self._execute_returning_attempt(
            stmt, error_msg="Database unavailable while marking portal attempt error."
        )

    async def initiate_grant_and_create_pending_session(
        self,
        attempt_id: UUID,
        tenant_id: UUID,
        grant_initiated_at: datetime,
        session_record: NetworkSessionRecord,
    ) -> tuple[PortalAttemptRecord, NetworkSessionRecord]:
        _assert_pending_session_invariant(session_record)
        if session_record.attempt_id != attempt_id or session_record.tenant_id != tenant_id:
            raise FailClosedError("Network session attempt_id/tenant_id mismatch.")

        stmt = self.build_grant_initiated_update(
            attempt_id,
            tenant_id,
            grant_initiated_at=None if self._use_db_clock else ensure_utc(grant_initiated_at),
        )
        session_row = NetworkSession(
            session_id=session_record.session_id,
            tenant_id=session_record.tenant_id,
            attempt_id=session_record.attempt_id,
            ap_id=session_record.ap_id,
            external_session_id=session_record.external_session_id,
            lifecycle_state=SessionLifecycleState.PENDING.value,
            observation_state=session_record.observation_state.value,
            started_at=None,
            ended_at=None,
            last_observed_at=session_record.last_observed_at,
            end_reason=None,
            bytes_in=0,
            bytes_out=0,
            location_snapshot=deepcopy(session_record.location_snapshot),
            created_at=ensure_utc(session_record.created_at),
            updated_at=ensure_utc(session_record.updated_at),
            row_version=session_record.row_version,
        )
        try:
            async with self._session.begin_nested():
                updated_attempt_row = (await self._session.execute(stmt)).scalar_one_or_none()
                if updated_attempt_row is None:
                    raise InvalidStateTransitionError(
                        "Cannot initiate grant: attempt is not in CONSENTED state."
                    )
                self._session.add(session_row)
                await self._session.flush()
        except InvalidStateTransitionError:
            raise
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while initiating grant and creating PENDING session."
            ) from exc

        return _orm_to_attempt_record(updated_attempt_row), _orm_to_session_record(session_row)


class InMemoryDeliveryRepository:
    """Thread/async-safe in-memory DeliveryRepository for unit tests."""

    def __init__(self, *, fail_on_error: Exception | None = None) -> None:
        self._attempts: dict[UUID, PortalAttemptRecord] = {}
        self._token_hashes: set[str] = set()
        self._sessions_by_attempt: dict[UUID, NetworkSessionRecord] = {}
        self._fail_on_error = fail_on_error
        self.fail_next_grant_session: Exception | None = None
        self.last_consent_rowcount: int | None = None
        self.last_decline_rowcount: int | None = None

    def _check_error(self) -> None:
        if self._fail_on_error is not None:
            raise self._fail_on_error

    async def create_attempt(self, record: PortalAttemptRecord) -> PortalAttemptRecord:
        self._check_error()
        if record.status != PortalAttemptStatus.INIT:
            raise InvalidStateTransitionError("New portal attempt must start in INIT status.")
        if record.attempt_id in self._attempts:
            raise FailClosedError("Duplicate attempt_id.")
        if record.token_hash in self._token_hashes:
            raise FailClosedError("Duplicate token_hash.")
        stored = record.model_copy(
            update={"entry_vendor_context_redacted": deepcopy(record.entry_vendor_context_redacted)}
        )
        self._attempts[stored.attempt_id] = stored
        self._token_hashes.add(stored.token_hash)
        return stored

    async def get_attempt(self, attempt_id: UUID) -> PortalAttemptRecord | None:
        self._check_error()
        stored = self._attempts.get(attempt_id)
        if stored is None:
            return None
        return stored.model_copy(
            update={"entry_vendor_context_redacted": deepcopy(stored.entry_vendor_context_redacted)}
        )

    async def get_session_by_attempt_id(self, attempt_id: UUID) -> NetworkSessionRecord | None:
        self._check_error()
        stored = self._sessions_by_attempt.get(attempt_id)
        if stored is None:
            return None
        return stored.model_copy(update={"location_snapshot": deepcopy(stored.location_snapshot)})

    async def transition_status(
        self,
        attempt_id: UUID,
        tenant_id: UUID,
        expected_status: PortalAttemptStatus,
        new_status: PortalAttemptStatus,
    ) -> AtomicAttemptUpdateResult:
        self._check_error()
        assert_transition(expected_status, new_status)
        existing = self._attempts.get(attempt_id)
        if (
            existing is None
            or existing.tenant_id != tenant_id
            or existing.status != expected_status
        ):
            return AtomicAttemptUpdateResult(rowcount=0, attempt=None)
        updated = existing.model_copy(update={"status": new_status})
        self._attempts[attempt_id] = updated
        return AtomicAttemptUpdateResult(rowcount=1, attempt=updated)

    async def atomic_transition_to_consented(
        self,
        attempt_id: UUID,
        token_hash: str,
        now: datetime,
    ) -> AtomicAttemptUpdateResult:
        self._check_error()
        now_utc = ensure_utc(now)
        existing = self._attempts.get(attempt_id)
        if (
            existing is None
            or not constant_time_equals(existing.token_hash, token_hash)
            or existing.status != PortalAttemptStatus.RENDERED
            or existing.expires_at <= now_utc
        ):
            self.last_consent_rowcount = 0
            return AtomicAttemptUpdateResult(rowcount=0, attempt=None)
        assert_transition(existing.status, PortalAttemptStatus.CONSENTED)
        updated = existing.model_copy(
            update={"status": PortalAttemptStatus.CONSENTED, "consented_at": now_utc}
        )
        self._attempts[attempt_id] = updated
        self.last_consent_rowcount = 1
        return AtomicAttemptUpdateResult(rowcount=1, attempt=updated)

    async def atomic_transition_to_declined(
        self,
        attempt_id: UUID,
        token_hash: str,
        now: datetime,
    ) -> AtomicAttemptUpdateResult:
        self._check_error()
        now_utc = ensure_utc(now)
        existing = self._attempts.get(attempt_id)
        if (
            existing is None
            or not constant_time_equals(existing.token_hash, token_hash)
            or existing.status != PortalAttemptStatus.RENDERED
            or existing.expires_at <= now_utc
        ):
            self.last_decline_rowcount = 0
            return AtomicAttemptUpdateResult(rowcount=0, attempt=None)
        assert_transition(existing.status, PortalAttemptStatus.DECLINED)
        updated = existing.model_copy(update={"status": PortalAttemptStatus.DECLINED})
        self._attempts[attempt_id] = updated
        self.last_decline_rowcount = 1
        return AtomicAttemptUpdateResult(rowcount=1, attempt=updated)

    async def atomic_mark_expired(
        self,
        attempt_id: UUID,
        now: datetime,
    ) -> AtomicAttemptUpdateResult:
        self._check_error()
        now_utc = ensure_utc(now)
        existing = self._attempts.get(attempt_id)
        if (
            existing is None
            or existing.status not in EXPIRABLE_ATTEMPT_STATUSES
            or existing.expires_at > now_utc
        ):
            return AtomicAttemptUpdateResult(rowcount=0, attempt=None)
        assert_transition(existing.status, PortalAttemptStatus.EXPIRED)
        updated = existing.model_copy(update={"status": PortalAttemptStatus.EXPIRED})
        self._attempts[attempt_id] = updated
        return AtomicAttemptUpdateResult(rowcount=1, attempt=updated)

    async def mark_error(
        self,
        attempt_id: UUID,
        tenant_id: UUID,
    ) -> AtomicAttemptUpdateResult:
        self._check_error()
        existing = self._attempts.get(attempt_id)
        if (
            existing is None
            or existing.tenant_id != tenant_id
            or existing.status not in ERRORABLE_ATTEMPT_STATUSES
        ):
            return AtomicAttemptUpdateResult(rowcount=0, attempt=None)
        assert_transition(existing.status, PortalAttemptStatus.ERROR)
        updated = existing.model_copy(update={"status": PortalAttemptStatus.ERROR})
        self._attempts[attempt_id] = updated
        return AtomicAttemptUpdateResult(rowcount=1, attempt=updated)

    async def initiate_grant_and_create_pending_session(
        self,
        attempt_id: UUID,
        tenant_id: UUID,
        grant_initiated_at: datetime,
        session_record: NetworkSessionRecord,
    ) -> tuple[PortalAttemptRecord, NetworkSessionRecord]:
        self._check_error()
        if self.fail_next_grant_session is not None:
            exc = self.fail_next_grant_session
            self.fail_next_grant_session = None
            raise exc
        _assert_pending_session_invariant(session_record)
        if session_record.attempt_id != attempt_id or session_record.tenant_id != tenant_id:
            raise FailClosedError("Network session attempt_id/tenant_id mismatch.")
        existing = self._attempts.get(attempt_id)
        if (
            existing is None
            or existing.tenant_id != tenant_id
            or existing.status != PortalAttemptStatus.CONSENTED
        ):
            raise InvalidStateTransitionError(
                "Cannot initiate grant: attempt is not in CONSENTED state."
            )
        if attempt_id in self._sessions_by_attempt:
            raise FailClosedError("Duplicate network session for attempt.")
        assert_transition(existing.status, PortalAttemptStatus.GRANT_INITIATED)
        updated_attempt = existing.model_copy(
            update={
                "status": PortalAttemptStatus.GRANT_INITIATED,
                "grant_initiated_at": ensure_utc(grant_initiated_at),
            }
        )
        stored_session = session_record.model_copy(
            update={
                "lifecycle_state": SessionLifecycleState.PENDING,
                "started_at": None,
                "ended_at": None,
                "location_snapshot": deepcopy(session_record.location_snapshot),
            }
        )
        self._attempts[attempt_id] = updated_attempt
        self._sessions_by_attempt[attempt_id] = stored_session
        return updated_attempt, stored_session

    # Test inspection helpers
    def list_attempts(self) -> tuple[PortalAttemptRecord, ...]:
        return tuple(self._attempts.values())

    def list_sessions(self) -> tuple[NetworkSessionRecord, ...]:
        return tuple(self._sessions_by_attempt.values())

    def update_session_for_test(self, attempt_id: UUID, session: NetworkSessionRecord) -> None:
        self._sessions_by_attempt[attempt_id] = session


__all__ = [
    "DeliveryRepository",
    "InMemoryDeliveryRepository",
    "SqlAlchemyDeliveryRepository",
]
