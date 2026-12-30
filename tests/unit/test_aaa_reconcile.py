"""Unit tests for CP1-11: AAA AccountingIngest, deduplication, INV-1, and reconciliation."""

from __future__ import annotations

import ast
import io
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from tests.conftest import fixed_clock as _fixed_clock

from swm.core.crypto import hash_mac
from swm.core.errors import FailClosedError
from swm.core.logging import configure_logging
from swm.db.enums import (
    AccountingEventType,
    AccountingMatchStatus,
    AnalyticsEventSource,
    AnalyticsEventType,
    SessionLifecycleState,
    SessionObservationState,
    SourceChannel,
)
from swm.db.models import AccessPoint, NetworkSession, PortalAttempt
from swm.modules.aaa import (
    AccountingEventInput,
    AccountingEventRecord,
    AccountingIngest,
    AuthDecisionInput,
    AuthDecisionType,
    InMemoryAaaRepository,
    NetworkSessionRecord,
    ObservationThresholds,
    SessionConcurrencyError,
    SessionReconciliationRecord,
    SqlAlchemyAaaRepository,
    resolve_aaa_tenant_id,
)
from swm.modules.aaa.repository import _orm_to_reconciliation_record
from swm.modules.analytics import (
    EventIngest,
    InMemoryAnalyticsEventRepository,
    PiiHandlingMode,
)

_TENANT_A = uuid.UUID("11111111-1111-1111-1111-111111111111")
_TENANT_B = uuid.UUID("22222222-2222-2222-2222-222222222222")
_LOC_A = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
_REV_A = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
_AP_A = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
_SALT = "test-mac-hash-pepper-secret-0123456789"


def _make_session_bundle(
    *,
    tenant_id: uuid.UUID = _TENANT_A,
    session_id: uuid.UUID | None = None,
    attempt_id: uuid.UUID | None = None,
    ap_id: uuid.UUID = _AP_A,
    location_id: uuid.UUID = _LOC_A,
    campaign_revision_id: uuid.UUID = _REV_A,
    external_session_id: str | None = None,
    lifecycle_state: SessionLifecycleState = SessionLifecycleState.PENDING,
    observation_state: SessionObservationState = SessionObservationState.UNKNOWN,
    started_at: datetime | None = None,
    ended_at: datetime | None = None,
    last_observed_at: datetime | None = None,
    end_reason: str | None = None,
    bytes_in: int = 0,
    bytes_out: int = 0,
    correlation_key: str | None = "corr-key-001",
    client_mac_hash: str | None = None,
    ap_mac_hash: str | None = None,
    created_at: datetime | None = None,
) -> SessionReconciliationRecord:
    base_ts = created_at or datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    sid = session_id or uuid.uuid4()
    aid = attempt_id or uuid.uuid4()
    c_mac_hash = client_mac_hash or hash_mac("02:00:00:00:00:01", _SALT, key_version="v1")
    a_mac_hash = ap_mac_hash or hash_mac("A8:BA:25:00:00:01", _SALT, key_version="v1")
    session = NetworkSessionRecord(
        session_id=sid,
        tenant_id=tenant_id,
        attempt_id=aid,
        ap_id=ap_id,
        external_session_id=external_session_id,
        lifecycle_state=lifecycle_state,
        observation_state=observation_state,
        started_at=started_at,
        ended_at=ended_at,
        last_observed_at=last_observed_at,
        end_reason=end_reason,
        bytes_in=bytes_in,
        bytes_out=bytes_out,
        location_snapshot={"location_id": str(location_id)},
        created_at=base_ts,
        updated_at=base_ts,
        row_version=1,
    )
    return SessionReconciliationRecord(
        session=session,
        location_id=location_id,
        campaign_revision_id=campaign_revision_id,
        source_channel=SourceChannel.WIFI,
        correlation_id=correlation_key,
        correlation_key=correlation_key,
        client_mac_hash=c_mac_hash,
        ap_mac_hash=a_mac_hash,
    )


def _build_ingest(
    now: datetime | None = None,
) -> tuple[InMemoryAaaRepository, InMemoryAnalyticsEventRepository, AccountingIngest]:
    aaa_repo = InMemoryAaaRepository()
    analytics_repo = InMemoryAnalyticsEventRepository()
    analytics = EventIngest(
        analytics_repo,
        pii_mode=PiiHandlingMode.REJECT,
        clock=_fixed_clock(now or datetime(2026, 12, 17, 8, 5, 0, tzinfo=UTC)),
    )
    ingest = AccountingIngest(
        aaa_repo,
        analytics,
        clock=_fixed_clock(now or datetime(2026, 12, 17, 8, 5, 0, tzinfo=UTC)),
    )
    return aaa_repo, analytics_repo, ingest


# ---------------------------------------------------------------------------
# 1. Full START -> INTERIM -> STOP lifecycle & analytics emission
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_full_start_interim_stop_lifecycle_and_utc_analytics() -> None:
    now = datetime(2026, 12, 17, 8, 10, 0, tzinfo=UTC)
    aaa_repo, analytics_repo, ingest = _build_ingest(now)
    bundle = _make_session_bundle()
    aaa_repo.add_session(bundle)

    ict = timezone(timedelta(hours=7))
    t_start = datetime(2026, 12, 17, 15, 0, 0, tzinfo=ict)  # 08:00:00 UTC
    t_interim = datetime(2026, 12, 17, 15, 5, 0, tzinfo=ict)  # 08:05:00 UTC
    t_stop = datetime(2026, 12, 17, 15, 10, 0, tzinfo=ict)  # 08:10:00 UTC

    res_start = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="rad-start-1",
            event_type="Start",  # type: ignore[arg-type]
            occurred_at=t_start,
            acct_session_id="acct-sess-001",
            attempt_id=bundle.session.attempt_id,
            bytes_in=0,
            bytes_out=0,
        )
    )
    assert res_start.deduplicated is False
    assert res_start.session_updated is True
    assert res_start.accounting_event.match_status == AccountingMatchStatus.MATCHED
    assert res_start.analytics_emitted == (AnalyticsEventType.SESSION_ACTIVE,)
    assert res_start.session is not None
    assert res_start.session.lifecycle_state == SessionLifecycleState.ACTIVE
    assert res_start.session.observation_state == SessionObservationState.FRESH
    assert res_start.session.external_session_id == "acct-sess-001"
    assert res_start.session.started_at == datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    assert res_start.session.ended_at is None
    assert res_start.session.row_version == 2

    res_interim = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="rad-interim-1",
            event_type="Interim-Update",  # type: ignore[arg-type]
            occurred_at=t_interim,
            acct_session_id="acct-sess-001",
            bytes_in=1024,
            bytes_out=2048,
            session_time_s=300,
        )
    )
    assert res_interim.deduplicated is False
    assert res_interim.session_updated is True
    assert res_interim.analytics_emitted == ()
    assert res_interim.session is not None
    assert res_interim.session.lifecycle_state == SessionLifecycleState.ACTIVE
    assert res_interim.session.observation_state == SessionObservationState.FRESH
    assert res_interim.session.last_observed_at == datetime(2026, 12, 17, 8, 5, 0, tzinfo=UTC)
    assert res_interim.session.bytes_in == 1024
    assert res_interim.session.bytes_out == 2048
    assert res_interim.session.row_version == 3

    res_stop = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="rad-stop-1",
            event_type="Stop",  # type: ignore[arg-type]
            occurred_at=t_stop,
            acct_session_id="acct-sess-001",
            bytes_in=4096,
            bytes_out=8192,
            session_time_s=600,
            terminate_cause="User-Request",
        )
    )
    assert res_stop.deduplicated is False
    assert res_stop.session_updated is True
    assert res_stop.analytics_emitted == (AnalyticsEventType.SESSION_ENDED,)
    assert res_stop.session is not None
    assert res_stop.session.lifecycle_state == SessionLifecycleState.ENDED
    assert res_stop.session.observation_state == SessionObservationState.FRESH
    assert res_stop.session.ended_at == datetime(2026, 12, 17, 8, 10, 0, tzinfo=UTC)
    assert res_stop.session.end_reason == "User-Request"
    assert res_stop.session.bytes_in == 4096
    assert res_stop.session.bytes_out == 8192
    assert res_stop.session.row_version == 4

    events = analytics_repo.list_events(_TENANT_A)
    assert len(events) == 2
    by_type = {ev.event_type: ev for ev in events}
    assert AnalyticsEventType.SESSION_ACTIVE in by_type
    assert AnalyticsEventType.SESSION_ENDED in by_type

    active_ev = by_type[AnalyticsEventType.SESSION_ACTIVE]
    assert active_ev.source == AnalyticsEventSource.AAA
    assert active_ev.location_id == _LOC_A
    assert active_ev.campaign_revision_id == _REV_A
    assert active_ev.ap_id == _AP_A
    assert active_ev.session_id == bundle.session.session_id
    assert active_ev.attempt_id == bundle.session.attempt_id
    assert active_ev.payload["acct_session_id"] == "acct-sess-001"

    ended_ev = by_type[AnalyticsEventType.SESSION_ENDED]
    assert ended_ev.payload["end_reason"] == "User-Request"
    assert ended_ev.payload["duration_s"] == 600
    assert ended_ev.payload["bytes_in"] == 4096
    assert ended_ev.payload["bytes_out"] == 8192


# ---------------------------------------------------------------------------
# 2. INV-1: Control/Data Plane Separation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_inv1_access_accept_and_missing_start_keep_session_pending() -> None:
    now = datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    aaa_repo, analytics_repo, ingest = _build_ingest(now)
    bundle = _make_session_bundle()
    aaa_repo.add_session(bundle)

    # Access-Accept alone MUST keep PENDING (never ACTIVE).
    accept_res = await ingest.handle_auth_decision(
        AuthDecisionInput(
            tenant_id=_TENANT_A,
            attempt_id=bundle.session.attempt_id,
            decision=AuthDecisionType.ACCESS_ACCEPT,
            occurred_at=now,
        )
    )
    assert accept_res.session_updated is True
    assert accept_res.lifecycle_state == SessionLifecycleState.PENDING
    stored = aaa_repo.get_session(_TENANT_A, bundle.session.session_id)
    assert stored is not None
    assert stored.lifecycle_state == SessionLifecycleState.PENDING
    assert stored.observation_state == SessionObservationState.UNKNOWN
    assert stored.started_at is None
    assert analytics_repo.count() == 0

    # INTERIM without START must stay PENDING and be quarantined.
    interim_res = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="rad-interim-no-start",
            event_type=AccountingEventType.INTERIM,
            occurred_at=now + timedelta(seconds=30),
            attempt_id=bundle.session.attempt_id,
            acct_session_id="acct-no-start",
            bytes_in=500,
        )
    )
    assert interim_res.accounting_event.match_status == AccountingMatchStatus.QUARANTINED
    assert interim_res.quarantine_reason == "interim_before_start"
    assert interim_res.session_updated is False
    assert interim_res.analytics_emitted == ()
    stored_after_interim = aaa_repo.get_session(_TENANT_A, bundle.session.session_id)
    assert stored_after_interim is not None
    assert stored_after_interim.lifecycle_state == SessionLifecycleState.PENDING

    # STOP without START must stay PENDING (never ENDED or ACTIVE).
    stop_res = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="rad-stop-no-start",
            event_type=AccountingEventType.STOP,
            occurred_at=now + timedelta(seconds=60),
            attempt_id=bundle.session.attempt_id,
            acct_session_id="acct-no-start",
            terminate_cause="Lost-Carrier",
        )
    )
    assert stop_res.accounting_event.match_status == AccountingMatchStatus.QUARANTINED
    assert stop_res.quarantine_reason == "stop_without_start"
    assert stop_res.session_updated is False
    stored_after_stop = aaa_repo.get_session(_TENANT_A, bundle.session.session_id)
    assert stored_after_stop is not None
    assert stored_after_stop.lifecycle_state == SessionLifecycleState.PENDING
    assert analytics_repo.count() == 0


@pytest.mark.asyncio
async def test_inv1_start_without_acct_session_id_and_access_reject() -> None:
    now = datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    aaa_repo, analytics_repo, ingest = _build_ingest(now)
    bundle_1 = _make_session_bundle(correlation_key="corr-1")
    bundle_2 = _make_session_bundle(correlation_key="corr-2")
    aaa_repo.add_session(bundle_1)
    aaa_repo.add_session(bundle_2)

    # START missing Acct-Session-Id -> quarantined, stays PENDING.
    no_sid = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="rad-start-no-sid",
            event_type=AccountingEventType.START,
            occurred_at=now,
            attempt_id=bundle_1.session.attempt_id,
            acct_session_id=None,
        )
    )
    assert no_sid.accounting_event.match_status == AccountingMatchStatus.QUARANTINED
    assert no_sid.quarantine_reason == "missing_acct_session_id"
    assert no_sid.session_updated is False
    s1 = aaa_repo.get_session(_TENANT_A, bundle_1.session.session_id)
    assert s1 is not None and s1.lifecycle_state == SessionLifecycleState.PENDING

    # Access-Reject moves PENDING -> FAILED (never STARTED).
    reject_res = await ingest.handle_auth_decision(
        AuthDecisionInput(
            tenant_id=_TENANT_A,
            attempt_id=bundle_2.session.attempt_id,
            decision=AuthDecisionType.ACCESS_REJECT,
            occurred_at=now,
            reason="grant_window_expired",
        )
    )
    assert reject_res.session_updated is True
    assert reject_res.lifecycle_state == SessionLifecycleState.FAILED
    assert reject_res.session is not None
    assert reject_res.session.started_at is None
    assert reject_res.session.end_reason == "grant_window_expired"
    assert analytics_repo.count() == 0

    # Non-accounting event type like "Access-Accept" must be rejected by AccountingEventInput.
    with pytest.raises(PydanticValidationError):
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="bad-type",
            event_type="Access-Accept",  # type: ignore[arg-type]
            occurred_at=now,
        )


# ---------------------------------------------------------------------------
# 3. Deduplication on (tenant_id, source_event_id)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_deduplication_per_tenant_and_concurrent_conflict_guard() -> None:
    now = datetime(2026, 12, 17, 9, 0, 0, tzinfo=UTC)
    aaa_repo, analytics_repo, ingest = _build_ingest(now)
    bundle_a = _make_session_bundle(tenant_id=_TENANT_A, correlation_key="corr-a")
    bundle_b = _make_session_bundle(tenant_id=_TENANT_B, correlation_key="corr-b")
    aaa_repo.add_session(bundle_a)
    aaa_repo.add_session(bundle_b)

    ev_a = AccountingEventInput(
        tenant_id=_TENANT_A,
        source_event_id="dup-evt-1",
        event_type=AccountingEventType.START,
        occurred_at=now,
        acct_session_id="sess-a",
        attempt_id=bundle_a.session.attempt_id,
    )
    first = await ingest.handle(ev_a)
    second = await ingest.handle(ev_a)

    assert first.deduplicated is False
    assert first.session_updated is True
    assert second.deduplicated is True
    assert second.session_updated is False
    assert second.analytics_emitted == ()
    assert second.accounting_event.acct_event_id == first.accounting_event.acct_event_id
    assert aaa_repo.accounting_event_count() == 1
    assert analytics_repo.count() == 1
    stored_a = aaa_repo.get_session(_TENANT_A, bundle_a.session.session_id)
    assert stored_a is not None and stored_a.row_version == 2

    # Same source_event_id on different tenant_id must NOT dedupe.
    ev_b = AccountingEventInput(
        tenant_id=_TENANT_B,
        source_event_id="dup-evt-1",
        event_type=AccountingEventType.START,
        occurred_at=now,
        acct_session_id="sess-b",
        attempt_id=bundle_b.session.attempt_id,
    )
    other = await ingest.handle(ev_b)
    assert other.deduplicated is False
    assert other.session_updated is True
    assert aaa_repo.accounting_event_count() == 2
    assert analytics_repo.count() == 2

    # Concurrent race: get_accounting_event_by_source_id returns None, but insert returns False.
    class _RaceRepo(InMemoryAaaRepository):
        async def get_accounting_event_by_source_id(
            self, tenant_id: uuid.UUID, source_event_id: str
        ) -> Any:
            return None

    race_repo = _RaceRepo()
    race_repo.add_session(
        _make_session_bundle(tenant_id=_TENANT_A, attempt_id=bundle_a.session.attempt_id)
    )
    race_analytics_repo = InMemoryAnalyticsEventRepository()
    race_ingest = AccountingIngest(
        race_repo,
        EventIngest(race_analytics_repo, pii_mode=PiiHandlingMode.REJECT, clock=_fixed_clock(now)),
        clock=_fixed_clock(now),
    )
    r1 = await race_ingest.handle(ev_a)
    r2 = await race_ingest.handle(ev_a)
    assert r1.deduplicated is False
    assert r2.deduplicated is True
    assert r2.session_updated is False
    assert r2.analytics_emitted == ()
    assert race_analytics_repo.count() == 1


# ---------------------------------------------------------------------------
# 4. Reconciliation keys, ambiguity, mismatch, late events, monotonic counters
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reconciliation_by_correlation_key_and_mac_hashes() -> None:
    now = datetime(2026, 12, 17, 9, 30, 0, tzinfo=UTC)
    aaa_repo, analytics_repo, ingest = _build_ingest(now)

    c_hash = hash_mac("02:00:00:00:00:99", _SALT, key_version="v1")
    a_hash = hash_mac("A8:BA:25:00:00:99", _SALT, key_version="v1")

    b_corr = _make_session_bundle(
        correlation_key="hpe_instant_on:site-1:abcd1234",
        client_mac_hash=hash_mac("02:00:00:00:00:11", _SALT, key_version="v1"),
    )
    b_mac = _make_session_bundle(
        correlation_key="hpe_instant_on:site-1:efgh5678",
        client_mac_hash=c_hash,
        ap_mac_hash=a_hash,
    )
    aaa_repo.add_session(b_corr)
    aaa_repo.add_session(b_mac)

    # Reconcile via correlation_key.
    res_corr = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="corr-start",
            event_type=AccountingEventType.START,
            occurred_at=now,
            acct_session_id="acct-corr-1",
            correlation_key="hpe_instant_on:site-1:abcd1234",
        )
    )
    assert res_corr.session is not None
    assert res_corr.session.session_id == b_corr.session.session_id
    assert res_corr.session.lifecycle_state == SessionLifecycleState.ACTIVE

    # Reconcile via client_mac_hash + ap_mac_hash.
    res_mac = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="mac-start",
            event_type=AccountingEventType.START,
            occurred_at=now,
            acct_session_id="acct-mac-1",
            client_mac_hash=c_hash,
            ap_mac_hash=a_hash,
        )
    )
    assert res_mac.session is not None
    assert res_mac.session.session_id == b_mac.session.session_id
    assert res_mac.session.lifecycle_state == SessionLifecycleState.ACTIVE
    assert analytics_repo.count() == 2


@pytest.mark.asyncio
async def test_unmatched_ambiguous_mismatch_and_monotonic_counters() -> None:
    now = datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC)
    aaa_repo, analytics_repo, ingest = _build_ingest(now)

    shared_mac_hash = hash_mac("02:00:00:00:00:77", _SALT, key_version="v1")
    b1 = _make_session_bundle(correlation_key="c1", client_mac_hash=shared_mac_hash)
    b2 = _make_session_bundle(correlation_key="c2", client_mac_hash=shared_mac_hash)
    aaa_repo.add_session(b1)
    aaa_repo.add_session(b2)

    # Cross-tenant isolation: tenant_b cannot match tenant_a's session.
    unmatched = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_B,
            source_event_id="cross-tenant-1",
            event_type=AccountingEventType.START,
            occurred_at=now,
            acct_session_id="acct-x",
            attempt_id=b1.session.attempt_id,
        )
    )
    assert unmatched.accounting_event.match_status == AccountingMatchStatus.UNMATCHED
    assert unmatched.accounting_event.session_id is None
    assert unmatched.session is None

    # Ambiguous MAC hash (2 open sessions) -> QUARANTINED.
    ambig = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="ambig-mac-1",
            event_type=AccountingEventType.START,
            occurred_at=now,
            acct_session_id="acct-ambig",
            client_mac_hash=shared_mac_hash,
        )
    )
    assert ambig.accounting_event.match_status == AccountingMatchStatus.QUARANTINED
    assert ambig.quarantine_reason == "ambiguous_mac_hash"
    assert ambig.session_updated is False

    # Start b1 properly.
    await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="b1-start",
            event_type=AccountingEventType.START,
            occurred_at=now,
            acct_session_id="acct-b1",
            attempt_id=b1.session.attempt_id,
            bytes_in=500,
            bytes_out=1000,
        )
    )

    # Mismatched client_mac_hash when matched by attempt_id -> QUARANTINED.
    mismatch = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="b1-mismatch",
            event_type=AccountingEventType.INTERIM,
            occurred_at=now + timedelta(seconds=10),
            attempt_id=b1.session.attempt_id,
            client_mac_hash=hash_mac("02:00:00:00:00:88", _SALT, key_version="v1"),
        )
    )
    assert mismatch.accounting_event.match_status == AccountingMatchStatus.QUARANTINED
    assert mismatch.quarantine_reason == "client_mac_hash_mismatch"

    # Out-of-order INTERIM with smaller counters must preserve monotonic bytes_in/bytes_out.
    interim_high = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="b1-interim-high",
            event_type=AccountingEventType.INTERIM,
            occurred_at=now + timedelta(seconds=60),
            acct_session_id="acct-b1",
            bytes_in=5000,
            bytes_out=9000,
        )
    )
    assert interim_high.session is not None
    assert interim_high.session.bytes_in == 5000

    interim_low = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="b1-interim-low",
            event_type=AccountingEventType.INTERIM,
            occurred_at=now + timedelta(seconds=30),
            acct_session_id="acct-b1",
            bytes_in=1200,
            bytes_out=2200,
        )
    )
    assert interim_low.session is not None
    assert interim_low.session.bytes_in == 5000
    assert interim_low.session.bytes_out == 9000
    assert interim_low.session.last_observed_at == now + timedelta(seconds=60)

    # STOP with occurred_at < started_at -> QUARANTINED.
    early_stop = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="b1-early-stop",
            event_type=AccountingEventType.STOP,
            occurred_at=now - timedelta(seconds=10),
            acct_session_id="acct-b1",
        )
    )
    assert early_stop.accounting_event.match_status == AccountingMatchStatus.QUARANTINED
    assert early_stop.quarantine_reason == "stop_before_start_timestamp"

    # Valid STOP -> ENDED, then late INTERIM -> QUARANTINED without duplicate SESSION_ENDED.
    valid_stop = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="b1-stop",
            event_type=AccountingEventType.STOP,
            occurred_at=now + timedelta(seconds=120),
            acct_session_id="acct-b1",
        )
    )
    assert valid_stop.session is not None
    assert valid_stop.session.lifecycle_state == SessionLifecycleState.ENDED

    late_interim = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="b1-late-interim",
            event_type=AccountingEventType.INTERIM,
            occurred_at=now + timedelta(seconds=150),
            acct_session_id="acct-b1",
        )
    )
    assert late_interim.accounting_event.match_status == AccountingMatchStatus.QUARANTINED
    assert late_interim.quarantine_reason == "session_already_terminal"
    assert analytics_repo.count() == 2  # only 1 SESSION_ACTIVE + 1 SESSION_ENDED


# ---------------------------------------------------------------------------
# 5. lifecycle_state vs observation_state separation (FRESH / STALE / UNKNOWN)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_observation_state_transitions_never_infer_ended() -> None:
    t0 = datetime(2026, 12, 17, 11, 0, 0, tzinfo=UTC)
    aaa_repo, analytics_repo, ingest = _build_ingest(t0)
    bundle = _make_session_bundle(created_at=t0)
    aaa_repo.add_session(bundle)

    await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="obs-start",
            event_type=AccountingEventType.START,
            occurred_at=t0,
            acct_session_id="acct-obs-1",
            attempt_id=bundle.session.attempt_id,
        )
    )
    thresholds = ObservationThresholds(stale_after_seconds=300, unknown_after_seconds=900)

    # At +100s (< 300s): still FRESH.
    s_fresh = await ingest.reconcile_observation_states(
        tenant_id=_TENANT_A, now=t0 + timedelta(seconds=100), thresholds=thresholds
    )
    assert s_fresh.updated_count == 0
    cur = aaa_repo.get_session(_TENANT_A, bundle.session.session_id)
    assert cur is not None
    assert cur.lifecycle_state == SessionLifecycleState.ACTIVE
    assert cur.observation_state == SessionObservationState.FRESH

    # At +400s (>= 300s, < 900s): observation_state -> STALE, lifecycle_state stays ACTIVE!
    s_stale = await ingest.reconcile_observation_states(
        tenant_id=_TENANT_A, now=t0 + timedelta(seconds=400), thresholds=thresholds
    )
    assert s_stale.updated_count == 1
    assert s_stale.stale_count == 1
    cur = aaa_repo.get_session(_TENANT_A, bundle.session.session_id)
    assert cur is not None
    assert cur.lifecycle_state == SessionLifecycleState.ACTIVE
    assert cur.observation_state == SessionObservationState.STALE
    assert cur.ended_at is None

    # At +1000s (>= 900s): observation_state -> UNKNOWN, lifecycle_state STILL ACTIVE (never ENDED).
    s_unknown = await ingest.reconcile_observation_states(
        tenant_id=_TENANT_A, now=t0 + timedelta(seconds=1000), thresholds=thresholds
    )
    assert s_unknown.updated_count == 1
    assert s_unknown.unknown_count == 1
    cur = aaa_repo.get_session(_TENANT_A, bundle.session.session_id)
    assert cur is not None
    assert cur.lifecycle_state == SessionLifecycleState.ACTIVE
    assert cur.observation_state == SessionObservationState.UNKNOWN
    assert cur.ended_at is None
    assert analytics_repo.count() == 1  # No SESSION_ENDED inferred!

    # A late Interim-Update restores observation_state -> FRESH.
    recovered = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="obs-interim-recover",
            event_type=AccountingEventType.INTERIM,
            occurred_at=t0 + timedelta(seconds=1010),
            acct_session_id="acct-obs-1",
            bytes_in=2048,
        )
    )
    assert recovered.session is not None
    assert recovered.session.lifecycle_state == SessionLifecycleState.ACTIVE
    assert recovered.session.observation_state == SessionObservationState.FRESH


# ---------------------------------------------------------------------------
# 6. FreeRADIUS normalization, PII/raw-MAC protection, and logging hygiene
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_freeradius_payload_normalization_and_no_raw_mac_leakage() -> None:
    stream = io.StringIO()
    configure_logging(level="INFO", service_name="swm-aaa-test", stream=stream)
    try:
        raw_client_mac = "AA:BB:CC:11:22:33"
        raw_ap_mac = "A8:BA:25:12:34:56"
        attempt_id = uuid.uuid4()
        ts = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)

        parsed = AccountingEventInput.from_freeradius_payload(
            {
                "Acct-Status-Type": "Interim-Update",
                "Acct-Session-Id": "fr-sess-99",
                "Acct-Unique-Session-Id": "fr-uniq-99",
                "User-Name": str(attempt_id),
                "Event-Timestamp": int(ts.timestamp()),
                "Calling-Station-Id": raw_client_mac,
                "Called-Station-Id": f"{raw_ap_mac}:#CTIN-Lab-DemoBasic",
                "Framed-IP-Address": "198.51.100.25",
                "NAS-IP-Address": "198.51.100.1",
                "Acct-Input-Gigawords": 1,
                "Acct-Input-Octets": 100,
                "Acct-Output-Gigawords": 0,
                "Acct-Output-Octets": 2500,
                "Acct-Session-Time": 120,
            },
            tenant_id=_TENANT_A,
            mac_hash_salt=_SALT,
            mac_hash_key_version="v1",
        )

        assert parsed.event_type == AccountingEventType.INTERIM
        assert parsed.attempt_id == attempt_id
        assert parsed.occurred_at == ts
        assert parsed.bytes_in == (2**32) + 100
        assert parsed.bytes_out == 2500
        assert parsed.client_mac_hash == hash_mac(raw_client_mac, _SALT, key_version="v1")
        assert parsed.ap_mac_hash == hash_mac(raw_ap_mac, _SALT, key_version="v1")

        # Raw MAC in client_mac_hash or naive datetime must be rejected.
        with pytest.raises(PydanticValidationError):
            AccountingEventInput(
                tenant_id=_TENANT_A,
                source_event_id="raw-mac-reject",
                event_type=AccountingEventType.START,
                occurred_at=ts,
                client_mac_hash=raw_client_mac,
            )
        with pytest.raises(PydanticValidationError):
            AccountingEventInput(
                tenant_id=_TENANT_A,
                source_event_id="naive-dt-reject",
                event_type=AccountingEventType.START,
                occurred_at=datetime(2026, 12, 17, 12, 0, 0),  # noqa: DTZ001
            )

        # Ingest quarantined event and verify neither stored counters nor logs contain raw MAC/IP.
        _aaa_repo, _, ingest = _build_ingest(ts)
        res = await ingest.handle(parsed)
        assert res.accounting_event.match_status == AccountingMatchStatus.UNMATCHED
        assert raw_client_mac not in str(res.accounting_event.counters)
        assert raw_ap_mac not in str(res.accounting_event.counters)
        assert "198.51.100.25" not in str(res.accounting_event.counters)
        assert raw_client_mac not in stream.getvalue()
        assert raw_ap_mac not in stream.getvalue()
    finally:
        logging.getLogger("swm").handlers.clear()


# ---------------------------------------------------------------------------
# 7. SqlAlchemyAaaRepository SQL compilation & Fail-Closed error wrapping
# ---------------------------------------------------------------------------


class _FailingSession:
    async def execute(self, stmt: Any) -> Any:
        _ = stmt
        raise OperationalError("SELECT 1", {}, Exception("db down"))


@pytest.mark.asyncio
async def test_sqlalchemy_aaa_repository_sql_and_fail_closed() -> None:
    now = datetime(2026, 12, 17, 12, 30, 0, tzinfo=UTC)
    bundle = _make_session_bundle(created_at=now)
    repo = SqlAlchemyAaaRepository(_FailingSession())  # type: ignore[arg-type]

    acct_record = AccountingEventInput(
        tenant_id=_TENANT_A,
        source_event_id="sql-1",
        event_type=AccountingEventType.START,
        occurred_at=now,
        acct_session_id="sql-sess-1",
    )

    rec = AccountingEventRecord(
        acct_event_id=uuid.uuid4(),
        tenant_id=_TENANT_A,
        session_id=bundle.session.session_id,
        source_event_id=acct_record.source_event_id,
        type=acct_record.event_type,
        occurred_at=now,
        received_at=now,
        counters={"bytes_in": 0, "bytes_out": 0},
        match_status=AccountingMatchStatus.MATCHED,
    )
    pg_dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    insert_sql = str(repo.build_insert_accounting_event_statement(rec).compile(dialect=pg_dialect))
    assert "ON CONFLICT (tenant_id, source_event_id) DO NOTHING" in insert_sql
    assert "RETURNING" in insert_sql

    update_sql = str(
        repo.build_session_update_statement(bundle.session, expected_row_version=1).compile(
            dialect=pg_dialect
        )
    )
    assert "UPDATE network_sessions" in update_sql
    assert "network_sessions.row_version =" in update_sql
    assert "RETURNING" in update_sql

    with pytest.raises(FailClosedError):
        await repo.get_accounting_event_by_source_id(_TENANT_A, "sql-1")

    with pytest.raises(FailClosedError):
        await repo.save_session_update(bundle.session, expected_row_version=1)

    # Optimistic concurrency error in InMemoryAaaRepository.
    mem_repo = InMemoryAaaRepository()
    mem_repo.add_session(bundle)
    with pytest.raises(SessionConcurrencyError):
        await mem_repo.save_session_update(bundle.session, expected_row_version=99)


# ---------------------------------------------------------------------------
# 8. INV-5: Zero vendor branching in modules/aaa
# ---------------------------------------------------------------------------


def test_aaa_module_has_zero_vendor_branching() -> None:
    aaa_dir = Path(__file__).resolve().parents[2] / "backend" / "src" / "swm" / "modules" / "aaa"
    py_files = sorted(aaa_dir.glob("*.py"))
    assert py_files, "Expected Python files in backend/src/swm/modules/aaa"

    vendor_re = re.compile(r"\b(hpe_instant_on|aruba|meraki|unifi|omada|mikrotik|ruckus)\b", re.I)
    for path in py_files:
        source = path.read_text(encoding="utf-8")
        assert not vendor_re.search(source), f"Vendor name found in {path.name}"
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert "vendor" not in node.id.lower(), (
                    f"Vendor identifier {node.id} in {path.name}"
                )


# ---------------------------------------------------------------------------
# 9. Audit-Hardening Regression Tests (CP1-11)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_aaa_correlation_key_alignment_with_delivery_and_legacy_fallback() -> None:
    now = datetime(2026, 12, 17, 13, 0, 0, tzinfo=UTC)
    sid = uuid.uuid4()
    aid = uuid.uuid4()
    ap_id = uuid.uuid4()
    loc_id = uuid.uuid4()
    rev_id = uuid.uuid4()

    ns = NetworkSession(
        session_id=sid,
        tenant_id=_TENANT_A,
        attempt_id=aid,
        ap_id=ap_id,
        lifecycle_state="PENDING",
        observation_state="UNKNOWN",
        bytes_in=0,
        bytes_out=0,
        location_snapshot={"location_id": str(loc_id)},
        created_at=now,
        updated_at=now,
        row_version=1,
    )
    pa = PortalAttempt(
        attempt_id=aid,
        tenant_id=_TENANT_A,
        ap_id=ap_id,
        campaign_revision_id=rev_id,
        token_hash="a" * 64,
        status="GRANT_INITIATED",
        client_mac_hash="v1:client",
        entry_vendor_context_redacted={"correlation_key": "hpe_instant_on:site-1:deadbeef"},
        expires_at=now + timedelta(minutes=5),
        correlation_id="http-req-id",
        source_channel="wifi",
        created_at=now,
    )
    ap = AccessPoint(
        ap_id=ap_id,
        tenant_id=_TENANT_A,
        location_id=loc_id,
        vendor_code="hpe_instant_on",
        ap_identifier="site-1",
        ap_mac_hash="v1:ap",
    )

    rec = _orm_to_reconciliation_record(ns, pa, ap)
    assert rec.correlation_key == "hpe_instant_on:site-1:deadbeef"

    # Legacy fallback when "reconciliation_key" is present
    pa_legacy = PortalAttempt(
        attempt_id=aid,
        tenant_id=_TENANT_A,
        ap_id=ap_id,
        campaign_revision_id=rev_id,
        token_hash="b" * 64,
        status="GRANT_INITIATED",
        client_mac_hash="v1:client",
        entry_vendor_context_redacted={"reconciliation_key": "legacy:key:1234"},
        expires_at=now + timedelta(minutes=5),
        correlation_id="http-req-id",
        source_channel="wifi",
        created_at=now,
    )
    rec_legacy = _orm_to_reconciliation_record(ns, pa_legacy, ap)
    assert rec_legacy.correlation_key == "legacy:key:1234"


def test_freeradius_rlm_rest_nested_json_and_date_string_parsing() -> None:
    attempt_id = uuid.uuid4()
    parsed = AccountingEventInput.from_freeradius_payload(
        {
            "Acct-Status-Type": {"type": "integer", "value": ["Start"]},
            "Acct-Session-Id": {"type": "string", "value": ["fr-rest-01"]},
            "Acct-Unique-Session-Id": {"type": "string", "value": ["fr-uniq-01"]},
            "User-Name": {"type": "string", "value": [str(attempt_id)]},
            "Event-Timestamp": {"type": "date", "value": ["Dec 17 2026 12:00:00 UTC"]},
            "Calling-Station-Id": {"type": "string", "value": ["02:11:22:33:44:55"]},
            "Called-Station-Id": {"type": "string", "value": ["A8:BA:25:00:00:01:CTIN-Lab"]},
            "Acct-Input-Octets": {"type": "integer", "value": [0]},
            "Acct-Output-Octets": {"type": "integer", "value": [0]},
            "Acct-Session-Time": {"type": "integer", "value": [0]},
        },
        tenant_id=_TENANT_A,
        mac_hash_salt=_SALT,
        mac_hash_key_version="v1",
    )
    assert parsed.event_type == AccountingEventType.START
    assert parsed.attempt_id == attempt_id
    assert parsed.acct_session_id == "fr-rest-01"
    assert parsed.occurred_at == datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
    assert parsed.bytes_in == 0
    assert parsed.bytes_out == 0
    assert parsed.session_time_s == 0

    # Naive date string without timezone must be rejected
    with pytest.raises(ValueError):
        AccountingEventInput.from_freeradius_payload(
            {
                "Acct-Status-Type": {"type": "integer", "value": ["Start"]},
                "Event-Timestamp": {"type": "date", "value": ["Dec 17 2026 12:00:00"]},
            },
            tenant_id=_TENANT_A,
            mac_hash_salt=_SALT,
        )


@pytest.mark.asyncio
async def test_reused_acct_session_id_prefers_open_session_and_rejects_attempt_mismatch() -> None:
    t0 = datetime(2026, 12, 17, 13, 30, 0, tzinfo=UTC)
    aaa_repo, _, ingest = _build_ingest(t0)

    old_ended = _make_session_bundle(
        external_session_id="reused-sid-1",
        lifecycle_state=SessionLifecycleState.ENDED,
        observation_state=SessionObservationState.FRESH,
        started_at=t0 - timedelta(hours=2),
        ended_at=t0 - timedelta(hours=1),
        last_observed_at=t0 - timedelta(hours=1),
        end_reason="Idle-Timeout",
        created_at=t0 - timedelta(hours=2),
    )
    new_pending = _make_session_bundle(
        external_session_id=None,
        lifecycle_state=SessionLifecycleState.PENDING,
        created_at=t0,
    )
    aaa_repo.add_session(old_ended)
    aaa_repo.add_session(new_pending)

    # New START with new attempt_id reusing old Acct-Session-Id must match new_pending
    res = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="reused-start-1",
            event_type=AccountingEventType.START,
            occurred_at=t0,
            acct_session_id="reused-sid-1",
            attempt_id=new_pending.session.attempt_id,
        )
    )
    assert res.accounting_event.match_status == AccountingMatchStatus.MATCHED
    assert res.session is not None
    assert res.session.session_id == new_pending.session.session_id
    assert res.session.lifecycle_state == SessionLifecycleState.ACTIVE

    # Mismatched attempt_id when matched by Acct-Session-Id -> QUARANTINED
    mismatch = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="reused-mismatch-1",
            event_type=AccountingEventType.INTERIM,
            occurred_at=t0 + timedelta(seconds=10),
            acct_session_id="reused-sid-1",
            attempt_id=uuid.uuid4(),
        )
    )
    assert mismatch.accounting_event.match_status == AccountingMatchStatus.QUARANTINED
    assert mismatch.quarantine_reason == "attempt_id_mismatch"


@pytest.mark.asyncio
async def test_atomic_rollback_on_concurrency_error_and_pending_observation_invariant() -> None:
    t0 = datetime(2026, 12, 17, 14, 0, 0, tzinfo=UTC)
    aaa_repo, analytics_repo, ingest = _build_ingest(t0)
    bundle = _make_session_bundle(created_at=t0)
    aaa_repo.add_session(bundle)

    # Simulate concurrent row_version bump before save_session_update runs
    class _StaleVersionRepo(InMemoryAaaRepository):
        async def find_session_by_attempt_id(
            self, tenant_id: uuid.UUID, attempt_id: uuid.UUID
        ) -> SessionReconciliationRecord | None:
            found = await super().find_session_by_attempt_id(tenant_id, attempt_id)
            if found is not None:
                return found.model_copy(
                    update={"session": found.session.model_copy(update={"row_version": 0})}
                )
            return None

    stale_repo = _StaleVersionRepo()
    stale_repo.add_session(bundle)
    stale_ingest = AccountingIngest(
        stale_repo,
        EventIngest(
            InMemoryAnalyticsEventRepository(),
            pii_mode=PiiHandlingMode.REJECT,
            clock=_fixed_clock(t0),
        ),
        clock=_fixed_clock(t0),
    )

    ev = AccountingEventInput(
        tenant_id=_TENANT_A,
        source_event_id="atomic-race-1",
        event_type=AccountingEventType.START,
        occurred_at=t0,
        acct_session_id="sess-race-1",
        attempt_id=bundle.session.attempt_id,
    )
    with pytest.raises(SessionConcurrencyError):
        await stale_ingest.handle(ev)
    # Accounting event MUST NOT be persisted when session update failed
    assert stale_repo.accounting_event_count() == 0

    # Retrying with normal repo succeeds
    ok = await ingest.handle(ev)
    assert ok.deduplicated is False
    assert ok.session_updated is True
    assert aaa_repo.accounting_event_count() == 1

    # ACCESS_ACCEPT followed by reconcile_observation_states keeps PENDING + UNKNOWN
    pending_bundle = _make_session_bundle(created_at=t0)
    aaa_repo.add_session(pending_bundle)
    await ingest.handle_auth_decision(
        AuthDecisionInput(
            tenant_id=_TENANT_A,
            attempt_id=pending_bundle.session.attempt_id,
            decision=AuthDecisionType.ACCESS_ACCEPT,
            occurred_at=t0,
        )
    )
    sweep = await ingest.reconcile_observation_states(
        tenant_id=_TENANT_A, now=t0 + timedelta(seconds=10)
    )
    pending_after = aaa_repo.get_session(_TENANT_A, pending_bundle.session.session_id)
    assert pending_after is not None
    assert pending_after.lifecycle_state == SessionLifecycleState.PENDING
    assert pending_after.observation_state == SessionObservationState.UNKNOWN
    assert pending_after.last_observed_at is None
    assert sweep.checked_count >= 1
    assert analytics_repo.count() == 1


@pytest.mark.asyncio
async def test_long_correlation_key_source_event_id_and_pii_safe_acct_session_id() -> None:
    t0 = datetime(2026, 12, 17, 14, 30, 0, tzinfo=UTC)
    long_corr = "corr-" + ("x" * 200)

    start_ev = AccountingEventInput.from_freeradius_payload(
        {
            "Acct-Status-Type": "Start",
            "Correlation-Key": long_corr,
            "Event-Timestamp": int(t0.timestamp()),
        },
        tenant_id=_TENANT_A,
        mac_hash_salt=_SALT,
    )
    stop_ev = AccountingEventInput.from_freeradius_payload(
        {
            "Acct-Status-Type": "Stop",
            "Correlation-Key": long_corr,
            "Event-Timestamp": int(t0.timestamp()),
        },
        tenant_id=_TENANT_A,
        mac_hash_salt=_SALT,
    )
    assert len(start_ev.source_event_id) <= 160
    assert len(stop_ev.source_event_id) <= 160
    assert start_ev.source_event_id != stop_ev.source_event_id

    # Missing Event-Timestamp at different received_at values produces identical source_event_id
    retry_1 = AccountingEventInput.from_freeradius_payload(
        {"Acct-Status-Type": "Start", "Acct-Session-Id": "sid-no-ts"},
        tenant_id=_TENANT_A,
        mac_hash_salt=_SALT,
        received_at=t0,
    )
    retry_2 = AccountingEventInput.from_freeradius_payload(
        {"Acct-Status-Type": "Start", "Acct-Session-Id": "sid-no-ts"},
        tenant_id=_TENANT_A,
        mac_hash_salt=_SALT,
        received_at=t0 + timedelta(seconds=5),
    )
    assert retry_1.source_event_id == retry_2.source_event_id

    # 12-hex and 10-digit Acct-Session-Id must not fail EventIngest under PiiHandlingMode.REJECT
    aaa_repo, analytics_repo, ingest = _build_ingest(t0)
    b_hex = _make_session_bundle(created_at=t0)
    b_num = _make_session_bundle(created_at=t0)
    aaa_repo.add_session(b_hex)
    aaa_repo.add_session(b_num)

    res_hex = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="hex-sid-start",
            event_type=AccountingEventType.START,
            occurred_at=t0,
            acct_session_id="aabbcc112233",
            attempt_id=b_hex.session.attempt_id,
        )
    )
    res_num = await ingest.handle(
        AccountingEventInput(
            tenant_id=_TENANT_A,
            source_event_id="num-sid-start",
            event_type=AccountingEventType.START,
            occurred_at=t0,
            acct_session_id="0912345678",
            attempt_id=b_num.session.attempt_id,
        )
    )
    assert res_hex.analytics_emitted == (AnalyticsEventType.SESSION_ACTIVE,)
    assert res_num.analytics_emitted == (AnalyticsEventType.SESSION_ACTIVE,)
    events = analytics_repo.list_events(_TENANT_A)
    assert len(events) == 2
    assert all("acct_session_id_sha256" in ev.payload for ev in events)
    assert all("acct_session_id" not in ev.payload for ev in events)


class _StubScalarResult:
    def __init__(self, values: list[Any]) -> None:
        self._values = values

    def scalar_one_or_none(self) -> Any:
        return self._values[0] if len(self._values) == 1 else None

    def scalars(self) -> _StubScalarResult:
        return self

    def all(self) -> list[Any]:
        return list(self._values)


class _StubTenantSession:
    def __init__(self, results: list[list[Any] | Exception]) -> None:
        self._results = list(results)

    async def execute(self, _stmt: Any) -> _StubScalarResult:
        nxt = self._results.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return _StubScalarResult(nxt)


@pytest.mark.asyncio
async def test_resolve_aaa_tenant_id_fail_closed_and_lookup_order() -> None:
    # Missing session fails closed
    with pytest.raises(FailClosedError):
        await resolve_aaa_tenant_id({}, session=None, mac_hash_pepper=_SALT)

    # DB error fails closed
    err_session: Any = _StubTenantSession([OperationalError("SELECT 1", {}, Exception("db down"))])
    with pytest.raises(FailClosedError):
        await resolve_aaa_tenant_id(
            {"User-Name": str(uuid.uuid4())},
            session=err_session,
            mac_hash_pepper=_SALT,
        )

    # Valid User-Name UUID resolves immediately
    user_session: Any = _StubTenantSession([[_TENANT_A]])
    assert (
        await resolve_aaa_tenant_id(
            {"User-Name": str(uuid.uuid4())},
            session=user_session,
            mac_hash_pepper=_SALT,
        )
        == _TENANT_A
    )

    # Valid Acct-Session-Id resolves when unique; ambiguous multi-tenant returns None
    acct_ok: Any = _StubTenantSession([[_TENANT_B]])
    assert (
        await resolve_aaa_tenant_id(
            {"Acct-Session-Id": "acct-uniq-1"},
            session=acct_ok,
            mac_hash_pepper=_SALT,
        )
        == _TENANT_B
    )
    acct_ambig: Any = _StubTenantSession([[_TENANT_A, _TENANT_B]])
    assert (
        await resolve_aaa_tenant_id(
            {"Acct-Session-Id": "acct-shared"},
            session=acct_ambig,
            mac_hash_pepper=_SALT,
        )
        is None
    )

    # Valid Called-Station-Id resolves via hashed AP MAC; ambiguous returns None
    called_ok: Any = _StubTenantSession([[_TENANT_A]])
    assert (
        await resolve_aaa_tenant_id(
            {"Called-Station-Id": "02-AA-BB-CC-DD-EE:CTIN-Lab"},
            session=called_ok,
            mac_hash_pepper=_SALT,
        )
        == _TENANT_A
    )
    called_ambig: Any = _StubTenantSession([[_TENANT_A, _TENANT_B]])
    assert (
        await resolve_aaa_tenant_id(
            {"Called-Station-Id": "02-AA-BB-CC-DD-EE:CTIN-Lab"},
            session=called_ambig,
            mac_hash_pepper=_SALT,
        )
        is None
    )
