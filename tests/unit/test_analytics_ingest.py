"""Unit tests for CP1-09: analytics EventIngest (dedupe, PII guard, snapshot, UTC) & AuditLogger."""

from __future__ import annotations

import io
import json
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from tests.conftest import fixed_clock as _fixed_clock

from swm.core.errors import ErrorCode, FailClosedError
from swm.core.logging import bind_log_context, configure_logging, reset_log_context
from swm.db.enums import (
    AnalyticsEventSource,
    AnalyticsEventStatus,
    AnalyticsEventType,
    AuditOutcome,
    SourceChannel,
)
from swm.db.models import AnalyticsEvent, AuditLog
from swm.modules.analytics import (
    AnalyticsEventRecord,
    AuditLogger,
    AuditLogInput,
    AuditLogRecord,
    EventIngest,
    EventInput,
    InMemoryAnalyticsEventRepository,
    InMemoryAuditLogRepository,
    PiiHandlingMode,
    PiiPolicyViolationError,
    SqlAlchemyAnalyticsEventRepository,
    SqlAlchemyAuditLogRepository,
)


def _base_event(
    *,
    tenant_id: uuid.UUID | None = None,
    source: AnalyticsEventSource = AnalyticsEventSource.SERVER,
    source_event_id: str = "evt-001",
    event_type: AnalyticsEventType = AnalyticsEventType.IMPRESSION,
    payload: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
    location_id: uuid.UUID | None = None,
    campaign_revision_id: uuid.UUID | None = None,
    ap_id: uuid.UUID | None = None,
    attempt_id: uuid.UUID | None = None,
    session_id: uuid.UUID | None = None,
) -> EventInput:
    return EventInput(
        tenant_id=tenant_id or uuid.UUID("11111111-1111-1111-1111-111111111111"),
        source=source,
        source_event_id=source_event_id,
        event_type=event_type,
        source_channel=SourceChannel.WIFI,
        occurred_at=occurred_at,
        attempt_id=attempt_id,
        session_id=session_id,
        campaign_revision_id=campaign_revision_id,
        location_id=location_id,
        ap_id=ap_id,
        payload=payload if payload is not None else {"cta": "connect_wifi"},
    )


# ---------------------------------------------------------------------------
# 1. Deduplication on (tenant_id, source, source_event_id)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_event_ingest_deduplicates_on_tenant_source_and_source_event_id() -> None:
    repo = InMemoryAnalyticsEventRepository()
    now = datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    ingest = EventIngest(repo, clock=_fixed_clock(now))

    tenant_a = uuid.UUID("11111111-1111-1111-1111-111111111111")
    tenant_b = uuid.UUID("22222222-2222-2222-2222-222222222222")

    first = await ingest.record(
        _base_event(tenant_id=tenant_a, source=AnalyticsEventSource.SERVER, source_event_id="dup-1")
    )
    second = await ingest.record(
        _base_event(tenant_id=tenant_a, source=AnalyticsEventSource.SERVER, source_event_id="dup-1")
    )

    assert first.deduplicated is False
    assert second.deduplicated is True
    assert second.event.event_id == first.event.event_id
    assert repo.count() == 1

    # Different tenant_id with same source + source_event_id must NOT dedupe.
    other_tenant = await ingest.record(
        _base_event(tenant_id=tenant_b, source=AnalyticsEventSource.SERVER, source_event_id="dup-1")
    )
    assert other_tenant.deduplicated is False
    assert other_tenant.event.event_id != first.event.event_id
    assert repo.count() == 2

    # Different source with same tenant_id + source_event_id must NOT dedupe.
    other_source = await ingest.record(
        _base_event(tenant_id=tenant_a, source=AnalyticsEventSource.CLIENT, source_event_id="dup-1")
    )
    assert other_source.deduplicated is False
    assert other_source.event.event_id != first.event.event_id
    assert repo.count() == 3


class _FakeScalarResult:
    def __init__(self, row: Any) -> None:
        self._row = row

    def scalar_one_or_none(self) -> Any:
        return self._row


class _FakeAsyncSession:
    def __init__(self, execute_results: list[Any] | None = None) -> None:
        self._results = list(execute_results or [])
        self.executed_statements: list[Any] = []
        self.added: list[Any] = []
        self.flushed = 0

    async def execute(self, statement: Any) -> _FakeScalarResult:
        self.executed_statements.append(statement)
        row = self._results.pop(0) if self._results else None
        return _FakeScalarResult(row)

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        self.flushed += 1


@pytest.mark.asyncio
async def test_sqlalchemy_analytics_repository_on_conflict_and_dedupe_paths() -> None:
    now = datetime(2026, 12, 17, 9, 0, 0, tzinfo=UTC)
    tenant_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
    event_id = uuid.UUID("33333333-3333-3333-3333-333333333333")
    record = AnalyticsEventRecord(
        event_id=event_id,
        tenant_id=tenant_id,
        source=AnalyticsEventSource.SERVER,
        source_event_id="sql-evt-1",
        event_type=AnalyticsEventType.CLICK,
        source_channel=SourceChannel.WIFI,
        occurred_at=now,
        received_at=now,
        payload={"button_name": "connect"},
        status=AnalyticsEventStatus.ACCEPTED,
    )

    orm_row = AnalyticsEvent(
        event_id=event_id,
        tenant_id=tenant_id,
        source=AnalyticsEventSource.SERVER.value,
        source_event_id="sql-evt-1",
        event_type=AnalyticsEventType.CLICK.value,
        source_channel=SourceChannel.WIFI.value,
        occurred_at=now,
        received_at=now,
        payload={"button_name": "connect"},
        status=AnalyticsEventStatus.ACCEPTED.value,
    )

    # Verify PostgreSQL ON CONFLICT (tenant_id, source, source_event_id) DO NOTHING RETURNING.
    insert_session = _FakeAsyncSession([orm_row])
    repo = SqlAlchemyAnalyticsEventRepository(insert_session)  # type: ignore[arg-type]
    compiled_sql = str(
        repo.build_insert_statement(record).compile(
            dialect=postgresql.dialect()  # type: ignore[no-untyped-call]
        )
    )
    assert "ON CONFLICT (tenant_id, source, source_event_id) DO NOTHING" in compiled_sql
    assert "RETURNING" in compiled_sql

    stored, inserted = await repo.insert_if_absent(record)
    assert inserted is True
    assert stored.event_id == event_id

    # Conflict path: INSERT returns None -> fallback SELECT returns existing row.
    conflict_session = _FakeAsyncSession([None, orm_row])
    conflict_repo = SqlAlchemyAnalyticsEventRepository(conflict_session)  # type: ignore[arg-type]
    existing, inserted_conflict = await conflict_repo.insert_if_absent(record)
    assert inserted_conflict is False
    assert existing.event_id == event_id
    assert len(conflict_session.executed_statements) == 2


# ---------------------------------------------------------------------------
# 2. PII / Sensitive Data Guard (INV-4, 05 §5.1)
# ---------------------------------------------------------------------------


_PII_CASES: list[tuple[str, dict[str, Any], str, AnalyticsEventSource]] = [
    ("vn_phone_value", {"phone": "0901234567"}, "0901234567", AnalyticsEventSource.SERVER),
    (
        "vn_phone_84",
        {"note": "call +84 90 123 4567 now"},
        "90 123 4567",
        AnalyticsEventSource.SERVER,
    ),
    (
        "vn_phone_paren_84",
        {"note": "call (+84) 901234567 now"},
        "901234567",
        AnalyticsEventSource.SERVER,
    ),
    (
        "vn_phone_paren_area",
        {"note": "tel (090) 123-4567"},
        "123-4567",
        AnalyticsEventSource.SERVER,
    ),
    (
        "intl_phone",
        {"note": "contact +1-415-555-2671"},
        "415-555-2671",
        AnalyticsEventSource.SERVER,
    ),
    ("email_value", {"email": "guest@demo.test"}, "guest@demo.test", AnalyticsEventSource.SERVER),
    (
        "email_in_note",
        {"nested": [{"info": "send to user.vip@example.org"}]},
        "user.vip@example.org",
        AnalyticsEventSource.SERVER,
    ),
    (
        "email_in_key",
        {"guest@demo.test": 1},
        "guest@demo.test",
        AnalyticsEventSource.SERVER,
    ),
    ("mac_colon", {"mac": "AA:BB:CC:11:22:33"}, "AA:BB:CC:11:22:33", AnalyticsEventSource.SERVER),
    (
        "mac_hyphen",
        {"note": "device aa-bb-cc-11-22-33"},
        "aa-bb-cc-11-22-33",
        AnalyticsEventSource.SERVER,
    ),
    (
        "mac_cisco_dot",
        {"note": "ap aabb.cc11.2233"},
        "aabb.cc11.2233",
        AnalyticsEventSource.SERVER,
    ),
    (
        "mac_bare_12_hex",
        {"note": "raw aabbcc112233 seen"},
        "aabbcc112233",
        AnalyticsEventSource.SERVER,
    ),
    (
        "raw_mac_in_hash_key",
        {"client_mac_hash": "v1:020000000001"},
        "020000000001",
        AnalyticsEventSource.SERVER,
    ),
    (
        "bearer_secret",
        {"note": "Authorization=Bearer super-secret-token-xyz"},
        "super-secret-token-xyz",
        AnalyticsEventSource.SERVER,
    ),
    (
        "jwt_secret",
        {"note": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.signaturepart123"},
        "eyJhbGciOiJIUzI1NiJ9",
        AnalyticsEventSource.SERVER,
    ),
    ("raw_ip_key", {"client_ip": "198.51.100.42"}, "198.51.100.42", AnalyticsEventSource.SERVER),
    ("src_ip_key", {"src_ip": "198.51.100.43"}, "198.51.100.43", AnalyticsEventSource.SERVER),
    ("nas_ip_key", {"nas_ip": "198.51.100.44"}, "198.51.100.44", AnalyticsEventSource.SERVER),
    ("identity_key", {"full_name": "Nguyen Van A"}, "Nguyen Van A", AnalyticsEventSource.SERVER),
    ("cccd_key", {"cccd": "079099001234"}, "079099001234", AnalyticsEventSource.SERVER),
    (
        "client_form_data",
        {"fields": {"consent": True}},
        "consent",
        AnalyticsEventSource.CLIENT,
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("case_name", "bad_payload", "leak_marker", "source"), _PII_CASES)
async def test_pii_payload_quarantined_and_never_leaks_to_storage_or_logs(
    case_name: str,
    bad_payload: dict[str, Any],
    leak_marker: str,
    source: AnalyticsEventSource,
) -> None:
    stream = io.StringIO()
    configure_logging(level="INFO", service_name="swm-test", stream=stream)
    try:
        repo = InMemoryAnalyticsEventRepository()
        ingest = EventIngest(repo, pii_mode=PiiHandlingMode.QUARANTINE)

        result = await ingest.record(
            _base_event(source=source, source_event_id=f"q-{case_name}", payload=bad_payload)
        )

        assert result.quarantined is True
        assert result.event.status == AnalyticsEventStatus.QUARANTINED
        assert result.quarantine_reasons
        assert result.event.payload["quarantine_reason"] == "pii_detected"

        dumped_payload = json.dumps(result.event.payload)
        assert leak_marker not in dumped_payload
        assert leak_marker not in stream.getvalue()
    finally:
        logging.getLogger("swm").handlers.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize(("case_name", "bad_payload", "leak_marker", "source"), _PII_CASES)
async def test_pii_payload_rejected_without_persisting_or_leaking(
    case_name: str,
    bad_payload: dict[str, Any],
    leak_marker: str,
    source: AnalyticsEventSource,
) -> None:
    stream = io.StringIO()
    configure_logging(level="INFO", service_name="swm-test", stream=stream)
    try:
        repo = InMemoryAnalyticsEventRepository()
        ingest = EventIngest(repo, pii_mode=PiiHandlingMode.REJECT)

        with pytest.raises(PiiPolicyViolationError) as exc_info:
            await ingest.record(
                _base_event(source=source, source_event_id=f"r-{case_name}", payload=bad_payload)
            )

        assert exc_info.value.http_status == 400
        assert exc_info.value.code == ErrorCode.VALIDATION
        assert repo.count() == 0
        assert leak_marker not in exc_info.value.message
        assert leak_marker not in stream.getvalue()
    finally:
        logging.getLogger("swm").handlers.clear()


@pytest.mark.asyncio
async def test_clean_analytics_payload_with_uuids_hashes_and_firmware_is_accepted() -> None:
    repo = InMemoryAnalyticsEventRepository()
    ingest = EventIngest(repo, pii_mode=PiiHandlingMode.REJECT)

    clean_payload = {
        "cta_id": "550e8400-e29b-41d4-a716-446655440000",
        "client_mac_hash": "v1:" + "a" * 64,
        "ap_mac_hash": "v1:" + "b" * 64,
        "firmware": "3.4.2.0",
        "score": "0.12345678",
        "button_name": "connect_wifi",
        "step_name": "welcome_banner",
        "duration_ms": 420,
    }
    result = await ingest.record(_base_event(source_event_id="clean-1", payload=clean_payload))

    assert result.quarantined is False
    assert result.deduplicated is False
    assert result.event.status == AnalyticsEventStatus.ACCEPTED
    assert result.event.payload == clean_payload


# ---------------------------------------------------------------------------
# 3. Context Snapshot & UTC Normalization (05 §5.1)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_snapshot_preservation_utc_normalization_and_skew_quarantine() -> None:
    repo = InMemoryAnalyticsEventRepository()
    received_clock = datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC)
    ingest = EventIngest(repo, clock=_fixed_clock(received_clock))

    loc_id = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    rev_id = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    ap_id = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
    attempt_id = uuid.UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")
    session_id = uuid.UUID("eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee")

    ict = timezone(timedelta(hours=7))
    occurred_local = datetime(2026, 12, 17, 16, 59, 0, tzinfo=ict)  # 09:59:00 UTC

    mutable_payload: dict[str, Any] = {"nested": {"step": "banner_view"}}
    result = await ingest.record(
        _base_event(
            source_event_id="snap-1",
            occurred_at=occurred_local,
            location_id=loc_id,
            campaign_revision_id=rev_id,
            ap_id=ap_id,
            attempt_id=attempt_id,
            session_id=session_id,
            payload=mutable_payload,
        )
    )
    # Mutating caller dict afterwards must not mutate stored payload.
    mutable_payload["nested"]["step"] = "tampered"

    ev = result.event
    assert ev.snapshot.location_id == loc_id
    assert ev.snapshot.campaign_revision_id == rev_id
    assert ev.snapshot.ap_id == ap_id
    assert ev.attempt_id == attempt_id
    assert ev.session_id == session_id
    assert ev.occurred_at == datetime(2026, 12, 17, 9, 59, 0, tzinfo=UTC)
    assert ev.occurred_at.tzinfo == UTC
    assert ev.received_at == received_clock
    assert ev.payload == {"nested": {"step": "banner_view"}}

    # Naive datetime must be rejected fail-closed.
    with pytest.raises(ValueError, match="Naive datetime"):
        _base_event(source_event_id="naive-1", occurred_at=datetime(2026, 12, 17, 10, 0, 0))  # noqa: DTZ001

    # Future skew beyond max_future_skew_seconds must be quarantined.
    skew_result = await ingest.record(
        _base_event(
            source_event_id="skew-1",
            occurred_at=received_clock + timedelta(seconds=301),
        )
    )
    assert skew_result.quarantined is True
    assert skew_result.event.status == AnalyticsEventStatus.QUARANTINED
    assert skew_result.event.payload["quarantine_reason"] == "timestamp_future_skew"


# ---------------------------------------------------------------------------
# 4. AuditLogger: Append-Only & Sensitive Field Masking
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_audit_logger_masks_secrets_and_pii_and_preserves_safe_fields() -> None:
    stream = io.StringIO()
    configure_logging(level="INFO", service_name="swm-test", stream=stream)
    audit_repo = InMemoryAuditLogRepository()
    fixed_ts = datetime(2026, 12, 17, 11, 30, 0, tzinfo=UTC)
    audit_logger = AuditLogger(audit_repo, clock=_fixed_clock(fixed_ts))

    tenant_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
    raw_detail: dict[str, Any] = {
        "phone": "0901234567",
        "email": "user@demo.test",
        "client_mac": "aa-bb-cc-11-22-33",
        "password": "super-secret-password",
        "shared_secret": "radius-shared-secret-999",
        "api_key": "ak_live_1234567890",
        "authorization": "Bearer top-secret-jwt-value",
        "cookie": "sessionid=xyz123secret",
        "client_mac_hash": "v1:" + "c" * 64,
        "export_rows": 42,
        "format": "csv",
        "reason": "Export requested for user@demo.test with mac AA:BB:CC:11:22:33",
        "nested": {
            "token": "nested-secret-token",
            "jwt_note": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.sigpart12345",
        },
    }

    tokens = bind_log_context(correlation_id="corr-audit-001")
    try:
        stored = await audit_logger.log(
            tenant_id=tenant_id,
            actor_id="admin@ctin.test",
            action="leads.export",
            resource_type="lead_export",
            resource_id="exp-001",
            outcome=AuditOutcome.SUCCESS,
            detail=raw_detail,
        )
    finally:
        reset_log_context(tokens)
        logging.getLogger("swm").handlers.clear()

    # Mutating caller dict must not affect persisted record.
    raw_detail["export_rows"] = 9999

    assert isinstance(stored, AuditLogRecord)
    assert audit_repo.count() == 1
    assert stored.correlation_id == "corr-audit-001"
    assert stored.occurred_at == fixed_ts
    assert stored.actor_id == "[REDACTED_EMAIL]"
    assert stored.detail["phone"] == "09***567"
    assert stored.detail["email"] == "u***@demo.test"
    assert stored.detail["client_mac"] == "AA:BB:CC:XX:XX:XX"
    assert stored.detail["password"] == "[REDACTED]"
    assert stored.detail["shared_secret"] == "[REDACTED]"
    assert stored.detail["api_key"] == "[REDACTED]"
    assert stored.detail["authorization"] == "[REDACTED]"
    assert stored.detail["cookie"] == "[REDACTED]"
    assert stored.detail["nested"]["token"] == "[REDACTED]"
    assert stored.detail["nested"]["jwt_note"] == "[REDACTED]"
    assert stored.detail["client_mac_hash"] == "v1:" + "c" * 64
    assert stored.detail["export_rows"] == 42
    assert stored.detail["format"] == "csv"
    assert "user@demo.test" not in stored.detail["reason"]
    assert "AA:BB:CC:11:22:33" not in stored.detail["reason"]

    serialized = stored.model_dump_json() + stream.getvalue()
    for secret in (
        "0901234567",
        "user@demo.test",
        "admin@ctin.test",
        "aa-bb-cc-11-22-33",
        "AA:BB:CC:11:22:33",
        "super-secret-password",
        "radius-shared-secret-999",
        "ak_live_1234567890",
        "top-secret-jwt-value",
        "sessionid=xyz123secret",
        "nested-secret-token",
        "eyJhbGciOiJIUzI1NiJ9",
    ):
        assert secret not in serialized


@pytest.mark.asyncio
async def test_audit_logger_is_strictly_append_only_and_uses_session_add_flush() -> None:
    for forbidden_method in ("update", "delete", "remove", "clear", "mutate"):
        assert not hasattr(AuditLogger, forbidden_method)
        assert not hasattr(InMemoryAuditLogRepository, forbidden_method)
        assert not hasattr(SqlAlchemyAuditLogRepository, forbidden_method)

    session = _FakeAsyncSession()
    sql_audit_repo = SqlAlchemyAuditLogRepository(session)  # type: ignore[arg-type]
    audit_logger = AuditLogger(sql_audit_repo)
    entry = AuditLogInput(
        actor_id="system",
        action="campaign.publish",
        resource_type="campaign_revision",
        resource_id="rev-1",
        outcome=AuditOutcome.SUCCESS,
        detail={"secret": "do-not-store"},
        occurred_at="2026-12-17T12:00:00+07:00",  # type: ignore[arg-type]
    )
    record = await audit_logger.record(entry)
    assert record.occurred_at == datetime(2026, 12, 17, 5, 0, 0, tzinfo=UTC)
    assert record.detail["secret"] == "[REDACTED]"
    assert session.flushed == 1
    assert len(session.added) == 1
    assert isinstance(session.added[0], AuditLog)


# ---------------------------------------------------------------------------
# 5. INV-5 Static Guard: Zero Vendor Branching in modules/analytics
# ---------------------------------------------------------------------------


def test_zero_vendor_branching_in_analytics_module() -> None:
    analytics_dir = (
        Path(__file__).resolve().parents[2] / "backend" / "src" / "swm" / "modules" / "analytics"
    )
    vendor_branch_re = re.compile(r"\bif\b[^\n]*vendor[^\n]*==")
    for py_file in analytics_dir.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        assert not vendor_branch_re.search(content), f"Vendor branching found in {py_file}"


@pytest.mark.asyncio
async def test_sqlalchemy_analytics_and_audit_repositories_normalize_db_errors() -> None:
    class _FailingSession:
        async def execute(self, statement: Any) -> Any:
            raise OperationalError("SELECT 1", {}, Exception("db down"))

        def add(self, obj: Any) -> None:
            _ = obj

        async def flush(self) -> None:
            raise OperationalError("INSERT", {}, Exception("db down"))

    failing = _FailingSession()
    analytics_repo = SqlAlchemyAnalyticsEventRepository(failing)  # type: ignore[arg-type]
    now = datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC)
    record = AnalyticsEventRecord(
        event_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        source=AnalyticsEventSource.SERVER,
        source_event_id="err-1",
        event_type=AnalyticsEventType.ERROR,
        source_channel=SourceChannel.WIFI,
        occurred_at=now,
        received_at=now,
        payload={},
        status=AnalyticsEventStatus.ACCEPTED,
    )
    with pytest.raises(FailClosedError):
        await analytics_repo.insert_if_absent(record)
    with pytest.raises(FailClosedError):
        await analytics_repo.get_by_dedupe_key(
            record.tenant_id, AnalyticsEventSource.SERVER, "err-1"
        )

    audit_repo = SqlAlchemyAuditLogRepository(failing)  # type: ignore[arg-type]
    audit_record = AuditLogRecord(
        audit_id=uuid.uuid4(),
        tenant_id=None,
        actor_id="system",
        action="test.fail",
        resource_type="test",
        outcome=AuditOutcome.FAILED,
        detail={},
        occurred_at=now,
    )
    with pytest.raises(FailClosedError):
        await audit_repo.append(audit_record)


@pytest.mark.asyncio
async def test_dirty_email_phone_in_audit_detail_and_quarantined_dedupe_reasons() -> None:
    audit_repo = InMemoryAuditLogRepository()
    audit_logger = AuditLogger(audit_repo)
    stored = await audit_logger.log(
        actor_id="system",
        action="audit.dirty",
        resource_type="test",
        outcome=AuditOutcome.SUCCESS,
        detail={
            "email": "admin@corp.com token=mysecret123",
            "phone": "0901234567 secret=xyz",
        },
        correlation_id="   ",
    )
    assert stored.correlation_id is None
    assert stored.detail["email"] == "[REDACTED]"
    assert stored.detail["phone"] == "[REDACTED]"
    assert "mysecret123" not in stored.model_dump_json()
    assert "xyz" not in stored.model_dump_json()

    event_repo = InMemoryAnalyticsEventRepository()
    ingest = EventIngest(event_repo, pii_mode=PiiHandlingMode.QUARANTINE)
    first = await ingest.record(
        _base_event(source_event_id="q-dup-1", payload={"phone": "0901234567"})
    )
    second = await ingest.record(
        _base_event(source_event_id="q-dup-1", payload={"phone": "0901234567"})
    )
    assert first.quarantined is True
    assert second.deduplicated is True
    assert second.quarantined is True
    assert second.quarantine_reasons == ("phone",)
