"""RADIUS/AAA AccountingIngest service: dedupe, reconciliation, INV-1, and analytics."""

from __future__ import annotations

import hashlib
import hmac
import logging
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from swm.core.crypto import hash_mac
from swm.core.errors import FailClosedError
from swm.core.time import ensure_utc, utc_now
from swm.db.enums import (
    AccountingEventType,
    AccountingMatchStatus,
    AnalyticsEventSource,
    AnalyticsEventType,
    SessionLifecycleState,
    SessionObservationState,
)
from swm.modules.aaa.errors import SessionConcurrencyError
from swm.modules.aaa.repository import AaaRepository, SqlAlchemyAaaRepository
from swm.modules.aaa.schemas import (
    AccountingEventInput,
    AccountingEventRecord,
    AccountingHandleResult,
    AuthDecisionInput,
    AuthDecisionResult,
    AuthDecisionType,
    NetworkSessionRecord,
    ObservationSweepResult,
    ObservationThresholds,
    SessionReconciliationRecord,
    classify_observation_state,
    extract_called_station_mac,
    get_freeradius_attr,
)
from swm.modules.analytics import EventInput, EventRecordResult, scan_payload_for_pii

__all__ = [
    "AccountingIngest",
    "AnalyticsEventEmitter",
    "resolve_aaa_tenant_id",
]

_logger = logging.getLogger("swm.modules.aaa.ingest")


class AnalyticsEventEmitter(Protocol):
    """Minimal analytics interface consumed by ``AccountingIngest`` (SDD §1.2)."""

    async def record(self, event: EventInput) -> EventRecordResult: ...


def _max_ts(a: datetime | None, b: datetime) -> datetime:
    utc_b = ensure_utc(b)
    if a is None:
        return utc_b
    utc_a = ensure_utc(a)
    return utc_a if utc_a >= utc_b else utc_b


def _build_sanitized_counters(
    event: AccountingEventInput,
    *,
    quarantine_reason: str | None = None,
) -> dict[str, Any]:
    counters: dict[str, Any] = {
        "bytes_in": event.bytes_in,
        "bytes_out": event.bytes_out,
    }
    if event.packets_in is not None:
        counters["packets_in"] = event.packets_in
    if event.packets_out is not None:
        counters["packets_out"] = event.packets_out
    if event.session_time_s is not None:
        counters["session_time_s"] = event.session_time_s
    if event.acct_session_id is not None:
        counters["acct_session_id"] = event.acct_session_id
    if event.acct_unique_id is not None:
        counters["acct_unique_id"] = event.acct_unique_id
    if event.terminate_cause is not None:
        counters["terminate_cause"] = event.terminate_cause
    if event.correlation_key is not None:
        counters["correlation_key"] = event.correlation_key
    if event.client_mac_hash is not None:
        counters["client_mac_hash"] = event.client_mac_hash
    if event.ap_mac_hash is not None:
        counters["ap_mac_hash"] = event.ap_mac_hash
    if quarantine_reason is not None:
        counters["quarantine_reason"] = quarantine_reason
    return counters


class AccountingIngest:
    """Ingest RADIUS Accounting (START/INTERIM/STOP) and reconcile ``network_sessions``."""

    def __init__(
        self,
        repository: AaaRepository,
        analytics: AnalyticsEventEmitter,
        *,
        observation_thresholds: ObservationThresholds | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._repository = repository
        self._analytics = analytics
        self._observation_thresholds = observation_thresholds or ObservationThresholds()
        self._clock = clock

    @classmethod
    def from_session(
        cls,
        session: AsyncSession,
        analytics: AnalyticsEventEmitter,
        *,
        observation_thresholds: ObservationThresholds | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> AccountingIngest:
        """Construct ``AccountingIngest`` backed by a SQLAlchemy ``AsyncSession``."""
        return cls(
            SqlAlchemyAaaRepository(session),
            analytics,
            observation_thresholds=observation_thresholds,
            clock=clock,
        )

    async def _reconcile_candidate(
        self, event: AccountingEventInput
    ) -> tuple[SessionReconciliationRecord | None, str | None]:
        """Resolve a single session within ``event.tenant_id`` in deterministic priority order."""
        if event.attempt_id is not None:
            by_attempt = await self._repository.find_session_by_attempt_id(
                event.tenant_id, event.attempt_id
            )
            if by_attempt is not None:
                return by_attempt, None

        if event.acct_session_id is not None:
            by_ext = await self._repository.find_sessions_by_external_id(
                event.tenant_id, event.acct_session_id
            )
            open_ext = [
                rec
                for rec in by_ext
                if rec.session.lifecycle_state
                in (SessionLifecycleState.PENDING, SessionLifecycleState.ACTIVE)
            ]
            if len(open_ext) > 1:
                return None, "ambiguous_acct_session_id"
            if len(open_ext) == 1:
                return open_ext[0], None
            if len(by_ext) > 1:
                return None, "ambiguous_acct_session_id"
            if len(by_ext) == 1:
                return by_ext[0], None

        if event.correlation_key is not None:
            by_corr = await self._repository.find_sessions_by_correlation_key(
                event.tenant_id, event.correlation_key
            )
            open_corr = [
                rec
                for rec in by_corr
                if rec.session.lifecycle_state
                in (SessionLifecycleState.PENDING, SessionLifecycleState.ACTIVE)
            ]
            if len(open_corr) > 1:
                return None, "ambiguous_correlation_key"
            if len(open_corr) == 1:
                return open_corr[0], None
            if len(by_corr) > 1:
                return None, "ambiguous_correlation_key"
            if len(by_corr) == 1:
                return by_corr[0], None

        if event.client_mac_hash is not None:
            by_mac: Sequence[
                SessionReconciliationRecord
            ] = await self._repository.find_open_sessions_by_mac_hashes(
                event.tenant_id,
                event.client_mac_hash,
                ap_mac_hash=event.ap_mac_hash,
            )
            if len(by_mac) > 1:
                return None, "ambiguous_mac_hash"
            if len(by_mac) == 1:
                return by_mac[0], None

        return None, None

    @staticmethod
    def _verify_bound_keys(
        candidate: SessionReconciliationRecord, event: AccountingEventInput
    ) -> str | None:
        session = candidate.session
        if event.attempt_id is not None and session.attempt_id != event.attempt_id:
            return "attempt_id_mismatch"
        if (
            session.external_session_id is not None
            and event.acct_session_id is not None
            and session.external_session_id != event.acct_session_id
        ):
            return "acct_session_id_mismatch"
        if (
            candidate.client_mac_hash is not None
            and event.client_mac_hash is not None
            and not hmac.compare_digest(candidate.client_mac_hash, event.client_mac_hash)
        ):
            return "client_mac_hash_mismatch"
        if (
            candidate.ap_mac_hash is not None
            and event.ap_mac_hash is not None
            and not hmac.compare_digest(candidate.ap_mac_hash, event.ap_mac_hash)
        ):
            return "ap_mac_hash_mismatch"
        return None

    @staticmethod
    def _compute_session_transition(
        candidate: SessionReconciliationRecord,
        event: AccountingEventInput,
        *,
        occurred_at: datetime,
        received_at: datetime,
    ) -> tuple[NetworkSessionRecord | None, AnalyticsEventType | None, str | None]:
        """Compute next ``NetworkSessionRecord`` under INV-1 & SDD §2.2 state machine."""
        current = candidate.session
        state = current.lifecycle_state

        if event.event_type == AccountingEventType.START:
            if event.acct_session_id is None:
                return None, None, "missing_acct_session_id"
            if state == SessionLifecycleState.PENDING:
                updated = current.model_copy(
                    update={
                        "external_session_id": event.acct_session_id,
                        "lifecycle_state": SessionLifecycleState.ACTIVE,
                        "observation_state": SessionObservationState.FRESH,
                        "started_at": occurred_at,
                        "ended_at": None,
                        "last_observed_at": occurred_at,
                        "bytes_in": max(current.bytes_in, event.bytes_in),
                        "bytes_out": max(current.bytes_out, event.bytes_out),
                        "updated_at": received_at,
                    }
                )
                return updated, AnalyticsEventType.SESSION_ACTIVE, None
            if state == SessionLifecycleState.ACTIVE:
                updated = current.model_copy(
                    update={
                        "observation_state": SessionObservationState.FRESH,
                        "last_observed_at": _max_ts(current.last_observed_at, occurred_at),
                        "bytes_in": max(current.bytes_in, event.bytes_in),
                        "bytes_out": max(current.bytes_out, event.bytes_out),
                        "updated_at": received_at,
                    }
                )
                return updated, None, None
            return None, None, "session_already_terminal"

        if event.event_type == AccountingEventType.INTERIM:
            if state == SessionLifecycleState.ACTIVE:
                updated = current.model_copy(
                    update={
                        "observation_state": SessionObservationState.FRESH,
                        "last_observed_at": _max_ts(current.last_observed_at, occurred_at),
                        "bytes_in": max(current.bytes_in, event.bytes_in),
                        "bytes_out": max(current.bytes_out, event.bytes_out),
                        "updated_at": received_at,
                    }
                )
                return updated, None, None
            if state == SessionLifecycleState.PENDING:
                return None, None, "interim_before_start"
            return None, None, "session_already_terminal"

        # event.event_type == AccountingEventType.STOP
        if state == SessionLifecycleState.ACTIVE:
            if current.started_at is None or occurred_at < current.started_at:
                return None, None, "stop_before_start_timestamp"
            updated = current.model_copy(
                update={
                    "lifecycle_state": SessionLifecycleState.ENDED,
                    "observation_state": SessionObservationState.FRESH,
                    "ended_at": occurred_at,
                    "last_observed_at": _max_ts(current.last_observed_at, occurred_at),
                    "end_reason": (event.terminate_cause or "acct_stop")[:64],
                    "bytes_in": max(current.bytes_in, event.bytes_in),
                    "bytes_out": max(current.bytes_out, event.bytes_out),
                    "updated_at": received_at,
                }
            )
            return updated, AnalyticsEventType.SESSION_ENDED, None
        if state == SessionLifecycleState.PENDING:
            return None, None, "stop_without_start"
        return None, None, "session_already_terminal"

    async def _emit_analytics_event(
        self,
        *,
        event_type: AnalyticsEventType,
        candidate: SessionReconciliationRecord,
        session: NetworkSessionRecord,
        occurred_at: datetime,
    ) -> None:
        if event_type == AnalyticsEventType.SESSION_ACTIVE:
            source_event_id = f"aaa:session_active:{session.session_id}"
            payload: dict[str, Any] = {
                "lifecycle_state": session.lifecycle_state.value,
                "observation_state": session.observation_state.value,
            }
        else:
            source_event_id = f"aaa:session_ended:{session.session_id}"
            duration_s: int | None = None
            if session.started_at is not None and session.ended_at is not None:
                duration_s = max(
                    0,
                    int(
                        (
                            ensure_utc(session.ended_at) - ensure_utc(session.started_at)
                        ).total_seconds()
                    ),
                )
            payload = {
                "lifecycle_state": session.lifecycle_state.value,
                "observation_state": session.observation_state.value,
                "end_reason": session.end_reason or "acct_stop",
                "bytes_in": session.bytes_in,
                "bytes_out": session.bytes_out,
            }
            if duration_s is not None:
                payload["duration_s"] = duration_s

        if session.external_session_id is not None:
            if scan_payload_for_pii(
                {"acct_session_id": session.external_session_id}
            ).has_violations:
                payload["acct_session_id_sha256"] = hashlib.sha256(
                    session.external_session_id.encode("utf-8")
                ).hexdigest()
            else:
                payload["acct_session_id"] = session.external_session_id
        if candidate.correlation_key is not None:
            if scan_payload_for_pii({"correlation_key": candidate.correlation_key}).has_violations:
                payload["correlation_key_sha256"] = hashlib.sha256(
                    candidate.correlation_key.encode("utf-8")
                ).hexdigest()
            else:
                payload["correlation_key"] = candidate.correlation_key
        if candidate.client_mac_hash is not None:
            payload["client_mac_hash"] = candidate.client_mac_hash
        if candidate.ap_mac_hash is not None:
            payload["ap_mac_hash"] = candidate.ap_mac_hash

        await self._analytics.record(
            EventInput(
                tenant_id=session.tenant_id,
                source=AnalyticsEventSource.AAA,
                source_event_id=source_event_id,
                event_type=event_type,
                source_channel=candidate.source_channel,
                occurred_at=occurred_at,
                attempt_id=session.attempt_id,
                session_id=session.session_id,
                campaign_revision_id=candidate.campaign_revision_id,
                location_id=candidate.location_id,
                ap_id=session.ap_id,
                payload=payload,
            )
        )

    async def handle(self, event: AccountingEventInput) -> AccountingHandleResult:
        """Process a RADIUS Accounting START / INTERIM / STOP event idempotently in UTC."""
        received_at = ensure_utc(self._clock())
        occurred_at = ensure_utc(event.occurred_at)

        existing = await self._repository.get_accounting_event_by_source_id(
            event.tenant_id, event.source_event_id
        )
        if existing is not None:
            existing_session: NetworkSessionRecord | None = None
            if existing.session_id is not None:
                bundle = await self._repository.get_session_by_id(
                    event.tenant_id, existing.session_id
                )
                existing_session = bundle.session if bundle is not None else None
            return AccountingHandleResult(
                accounting_event=existing,
                session=existing_session,
                deduplicated=True,
                session_updated=False,
                analytics_emitted=(),
                quarantine_reason=existing.counters.get("quarantine_reason"),
            )

        candidate, reconcile_quarantine = await self._reconcile_candidate(event)

        updated_session: NetworkSessionRecord | None = None
        analytics_to_emit: AnalyticsEventType | None = None
        quarantine_reason: str | None = reconcile_quarantine

        if quarantine_reason is not None:
            match_status = AccountingMatchStatus.QUARANTINED
            linked_session_id: UUID | None = None
        elif candidate is None:
            match_status = AccountingMatchStatus.UNMATCHED
            linked_session_id = None
        else:
            key_mismatch = self._verify_bound_keys(candidate, event)
            if key_mismatch is not None:
                match_status = AccountingMatchStatus.QUARANTINED
                linked_session_id = None
                quarantine_reason = key_mismatch
            else:
                updated_session, analytics_to_emit, transition_quarantine = (
                    self._compute_session_transition(
                        candidate,
                        event,
                        occurred_at=occurred_at,
                        received_at=received_at,
                    )
                )
                if transition_quarantine is not None:
                    match_status = AccountingMatchStatus.QUARANTINED
                    linked_session_id = None
                    quarantine_reason = transition_quarantine
                else:
                    match_status = AccountingMatchStatus.MATCHED
                    linked_session_id = candidate.session.session_id

        counters = _build_sanitized_counters(event, quarantine_reason=quarantine_reason)
        acct_record = AccountingEventRecord(
            acct_event_id=uuid.uuid4(),
            tenant_id=event.tenant_id,
            session_id=linked_session_id,
            source_event_id=event.source_event_id,
            type=event.event_type,
            occurred_at=occurred_at,
            received_at=received_at,
            counters=counters,
            match_status=match_status,
        )

        (
            stored_acct,
            inserted,
            updated_persisted,
        ) = await self._repository.record_accounting_and_update_session(
            acct_record,
            updated_session=updated_session,
            expected_row_version=(
                candidate.session.row_version
                if updated_session is not None and candidate is not None
                else None
            ),
        )
        if not inserted:
            conflict_session: NetworkSessionRecord | None = None
            if stored_acct.session_id is not None:
                bundle = await self._repository.get_session_by_id(
                    event.tenant_id, stored_acct.session_id
                )
                conflict_session = bundle.session if bundle is not None else None
            return AccountingHandleResult(
                accounting_event=stored_acct,
                session=conflict_session,
                deduplicated=True,
                session_updated=False,
                analytics_emitted=(),
                quarantine_reason=stored_acct.counters.get("quarantine_reason"),
            )

        if quarantine_reason is not None:
            _logger.warning(
                "Quarantined AAA accounting event",
                extra={
                    "tenant_id": str(event.tenant_id),
                    "source_event_id": event.source_event_id,
                    "event_type": event.event_type.value,
                    "quarantine_reason": quarantine_reason,
                },
            )

        persisted_session: NetworkSessionRecord | None = (
            updated_persisted
            if updated_persisted is not None
            else (candidate.session if candidate is not None else None)
        )
        session_updated = updated_persisted is not None
        emitted_types: tuple[AnalyticsEventType, ...] = ()

        if (
            session_updated
            and persisted_session is not None
            and candidate is not None
            and analytics_to_emit is not None
        ):
            await self._emit_analytics_event(
                event_type=analytics_to_emit,
                candidate=candidate,
                session=persisted_session,
                occurred_at=occurred_at,
            )
            emitted_types = (analytics_to_emit,)

        return AccountingHandleResult(
            accounting_event=stored_acct,
            session=persisted_session,
            deduplicated=False,
            session_updated=session_updated,
            analytics_emitted=emitted_types,
            quarantine_reason=quarantine_reason,
        )

    async def handle_auth_decision(self, decision: AuthDecisionInput) -> AuthDecisionResult:
        """Record a RADIUS Access-Accept / Access-Reject decision without violating INV-1.

        ``Access-Accept`` alone NEVER transitions ``network_sessions`` to ``ACTIVE``.
        """
        received_at = ensure_utc(self._clock())
        occurred_at = ensure_utc(decision.occurred_at)
        bundle = await self._repository.find_session_by_attempt_id(
            decision.tenant_id, decision.attempt_id
        )
        if bundle is None:
            return AuthDecisionResult(session=None, session_updated=False, lifecycle_state=None)

        current = bundle.session
        if decision.decision == AuthDecisionType.ACCESS_ACCEPT:
            if current.lifecycle_state != SessionLifecycleState.PENDING:
                return AuthDecisionResult(
                    session=current,
                    session_updated=False,
                    lifecycle_state=current.lifecycle_state,
                )
            updated = current.model_copy(
                update={
                    "lifecycle_state": SessionLifecycleState.PENDING,
                    "observation_state": SessionObservationState.UNKNOWN,
                    "updated_at": received_at,
                }
            )
            persisted = await self._repository.save_session_update(
                updated, expected_row_version=current.row_version
            )
            return AuthDecisionResult(
                session=persisted,
                session_updated=True,
                lifecycle_state=persisted.lifecycle_state,
            )

        # ACCESS_REJECT
        if current.lifecycle_state != SessionLifecycleState.PENDING:
            return AuthDecisionResult(
                session=current,
                session_updated=False,
                lifecycle_state=current.lifecycle_state,
            )
        updated = current.model_copy(
            update={
                "lifecycle_state": SessionLifecycleState.FAILED,
                "observation_state": SessionObservationState.FRESH,
                "started_at": None,
                "ended_at": occurred_at,
                "last_observed_at": _max_ts(current.last_observed_at, occurred_at),
                "end_reason": (decision.reason or "access_reject")[:64],
                "updated_at": received_at,
            }
        )
        persisted = await self._repository.save_session_update(
            updated, expected_row_version=current.row_version
        )
        return AuthDecisionResult(
            session=persisted,
            session_updated=True,
            lifecycle_state=persisted.lifecycle_state,
        )

    async def reconcile_observation_states(
        self,
        *,
        tenant_id: UUID | None = None,
        now: datetime | None = None,
        thresholds: ObservationThresholds | None = None,
    ) -> ObservationSweepResult:
        """Update ``observation_state`` (FRESH -> STALE -> UNKNOWN) without inferring ``ENDED``."""
        reference_now = ensure_utc(now) if now is not None else ensure_utc(self._clock())
        effective_thresholds = thresholds or self._observation_thresholds
        sessions = await self._repository.list_observable_sessions(tenant_id=tenant_id)

        updated_ids: list[UUID] = []
        stale_count = 0
        unknown_count = 0

        for session in sessions:
            next_obs = classify_observation_state(
                session, now=reference_now, thresholds=effective_thresholds
            )
            if next_obs == SessionObservationState.STALE:
                stale_count += 1
            elif next_obs == SessionObservationState.UNKNOWN:
                unknown_count += 1

            if next_obs != session.observation_state:
                updated = session.model_copy(
                    update={
                        "observation_state": next_obs,
                        "updated_at": reference_now,
                    }
                )
                try:
                    persisted = await self._repository.save_session_update(
                        updated, expected_row_version=session.row_version
                    )
                except SessionConcurrencyError:
                    _logger.warning(
                        "Skipped concurrent session during observation-state sweep",
                        extra={"session_id": str(session.session_id)},
                    )
                    continue
                updated_ids.append(persisted.session_id)

        return ObservationSweepResult(
            checked_count=len(sessions),
            updated_count=len(updated_ids),
            stale_count=stale_count,
            unknown_count=unknown_count,
            updated_session_ids=tuple(updated_ids),
        )


async def resolve_aaa_tenant_id(
    payload: Mapping[str, Any],
    *,
    session: AsyncSession | None,
    mac_hash_pepper: str,
    mac_hash_key_version: str = "v1",
) -> UUID | None:
    """Resolve authoritative ``tenant_id`` server-side from FreeRADIUS attributes (INV-2)."""
    if session is None:
        raise FailClosedError("Database session unavailable under fail-closed policy.")

    attempt_id: UUID | None = None
    raw_user = get_freeradius_attr(payload, "User-Name", "attempt_id")
    if raw_user is not None and str(raw_user).strip():
        try:
            attempt_id = UUID(str(raw_user).strip())
        except ValueError:
            attempt_id = None

    acct_session_id: str | None = None
    raw_acct_sid = get_freeradius_attr(payload, "Acct-Session-Id")
    if raw_acct_sid is not None and str(raw_acct_sid).strip():
        acct_session_id = str(raw_acct_sid).strip()

    ap_mac_hash: str | None = None
    raw_called = get_freeradius_attr(payload, "Called-Station-Id")
    if raw_called is not None and str(raw_called).strip():
        try:
            ap_mac: str | None = extract_called_station_mac(str(raw_called))
        except ValueError:
            ap_mac = None
        if ap_mac is not None:
            ap_mac_hash = hash_mac(ap_mac, mac_hash_pepper, key_version=mac_hash_key_version)

    repo = SqlAlchemyAaaRepository(session)
    return await repo.resolve_tenant_id_from_attributes(
        attempt_id=attempt_id,
        acct_session_id=acct_session_id,
        ap_mac_hash=ap_mac_hash,
    )
