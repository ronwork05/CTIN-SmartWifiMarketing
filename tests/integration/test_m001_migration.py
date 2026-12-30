# ruff: noqa: E501, S608
"""CP1-04 integration tests for Alembic migration ``m001_cp1_foundation``.

* Offline tests (always run): metadata, indexes, CHECKs, generated ``--sql`` for upgrade/downgrade,
  seed constants and static guards.
* Live tests (PostgreSQL 16): run ``upgrade -> downgrade -> upgrade``, verify seed and DB-level
  state-machine enforcement. They need ``SWM_TEST_DATABASE_URL`` pointing at a *dedicated, empty*
  database whose name contains ``test`` (the public schema is DROPPED/RECREATED), e.g.::

      SWM_TEST_DATABASE_URL=postgresql+asyncpg://<user>:<pass>@<host>:5432/swm_test
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import CheckConstraint, DateTime, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.schema import CreateIndex, CreateTable
from sqlalchemy.sql.elements import TextClause

import swm.db.models  # noqa: F401
from swm.db import seed as seed_module
from swm.db.base import Base, UTCDateTime
from swm.db.enums import (
    PORTAL_ATTEMPT_ALLOWED_TRANSITIONS,
    SESSION_LIFECYCLE_ALLOWED_TRANSITIONS,
    PortalAttemptStatus,
    SessionLifecycleState,
)
from swm.db.models import AccessPoint, Campaign, CampaignRevision, Location, Tenant
from swm.db.seed import (
    SEED_AP22_ID,
    SEED_DEFAULT_CAMPAIGN_ID,
    SEED_DEFAULT_REVISION_ID,
    SEED_LOCATION_ID,
    SEED_TENANT_ID,
    seed_cp1_foundation,
    seed_sql_statements,
)
from swm.db.session import (
    create_async_engine_from_url,
    create_session_factory,
    normalize_async_database_url,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
DB_PACKAGE_DIR = BACKEND_DIR / "src" / "swm" / "db"
MIGRATION_FILE = BACKEND_DIR / "alembic" / "versions" / "m001_cp1_foundation.py"

CP1_TABLES = {
    "tenants",
    "locations",
    "access_points",
    "campaigns",
    "campaign_revisions",
    "portal_attempts",
    "network_sessions",
    "accounting_events",
    "analytics_events",
    "audit_logs",
}
LEGACY_POC_TABLES = ("projects", "deployment_sites", "portal_sessions", "audit_events")
EXPECTED_FUNCTIONS = {
    "swm_prevent_tenant_code_change",
    "swm_prevent_location_cycle",
    "swm_validate_ap_allowed_grant_hosts",
    "swm_enforce_campaign_revision_immutability",
    "swm_enforce_portal_attempt_transition",
    "swm_enforce_network_session_transition",
    "swm_prevent_audit_logs_mutation",
}


def _alembic_config() -> Config:
    return Config(str(BACKEND_DIR / "alembic.ini"))


def _offline_sql(direction: str) -> str:
    buffer = io.StringIO()
    cfg = _alembic_config()
    cfg.output_buffer = buffer
    if direction == "upgrade":
        command.upgrade(cfg, "m001_cp1_foundation", sql=True)
    else:
        command.downgrade(cfg, "m001_cp1_foundation:base", sql=True)
    return buffer.getvalue()


@pytest.fixture(scope="module")
def upgrade_sql() -> str:
    return _offline_sql("upgrade")


@pytest.fixture(scope="module")
def downgrade_sql() -> str:
    return _offline_sql("downgrade")


# ---------------------------------------------------------------------------
# Offline tests (always executed)
# ---------------------------------------------------------------------------


def test_metadata_has_all_ten_cp1_tables_and_no_poc_names() -> None:
    assert CP1_TABLES.issubset(set(Base.metadata.tables))
    assert not set(LEGACY_POC_TABLES) & set(Base.metadata.tables)
    migration_source = MIGRATION_FILE.read_text(encoding="utf-8")
    for legacy in LEGACY_POC_TABLES:
        assert not re.search(rf"\b{legacy}\b", migration_source)


def test_all_timestamps_are_timezone_aware_utc_columns() -> None:
    for table in Base.metadata.tables.values():
        for column in table.columns:
            assert not isinstance(column.type, DateTime), f"{table.name}.{column.name}"
            if isinstance(column.type, UTCDateTime):
                assert column.type.impl.timezone is True


def test_utc_datetime_type_rejects_naive_and_normalizes_to_utc() -> None:
    utc_type = UTCDateTime()
    dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    with pytest.raises(ValueError, match="Naive datetime"):
        utc_type.process_bind_param(datetime(2026, 12, 17, 10, 0, 0), dialect)  # noqa: DTZ001
    ict = timezone(timedelta(hours=7))
    bound = utc_type.process_bind_param(datetime(2026, 12, 17, 17, 30, tzinfo=ict), dialect)
    assert bound == datetime(2026, 12, 17, 10, 30, tzinfo=UTC)
    assert bound is not None
    assert bound.utcoffset() == timedelta(0)
    assert utc_type.process_bind_param(None, dialect) is None
    assert utc_type.process_result_value(None, dialect) is None
    result = utc_type.process_result_value(datetime(2026, 12, 17, 17, 30, tzinfo=ict), dialect)
    assert result == datetime(2026, 12, 17, 10, 30, tzinfo=UTC)


def test_required_indexes_from_planning_05_section_2_7_exist() -> None:
    tables = Base.metadata.tables

    def index_names(table: str) -> set[str]:
        return {str(ix.name) for ix in tables[table].indexes}

    def unique_column_sets(table: str) -> set[tuple[str, ...]]:
        found: set[tuple[str, ...]] = set()
        for constraint in tables[table].constraints:
            if constraint.__class__.__name__ == "UniqueConstraint":
                found.add(tuple(c.name for c in constraint.columns))  # type: ignore[attr-defined]
        return found

    # Replay / token lookup
    assert ("token_hash",) in unique_column_sets("portal_attempts")
    assert "ix_portal_attempts_status_expires_at" in index_names("portal_attempts")
    # Analytics over time
    assert "ix_analytics_events_tenant_type_occurred" in index_names("analytics_events")
    assert "ix_analytics_events_tenant_rev_occurred" in index_names("analytics_events")
    # Device Visits
    assert "ix_portal_attempts_device_visits" in index_names("portal_attempts")
    # Resolver
    assert "ix_campaign_revisions_resolver" in index_names("campaign_revisions")
    # RADIUS reconciliation
    assert "ix_network_sessions_external_session_id" in index_names("network_sessions")
    assert ("tenant_id", "source_event_id") in unique_column_sets("accounting_events")
    # Tenant isolation / dedupe contracts (05 §2.2-2.6)
    assert ("tenant_id", "source", "source_event_id") in unique_column_sets("analytics_events")
    assert ("tenant_id", "vendor_code", "ap_identifier") in unique_column_sets("access_points")
    assert ("attempt_id",) in unique_column_sets("network_sessions")
    assert "uq_campaigns_one_default_per_tenant" in index_names("campaigns")
    assert ("campaign_id", "revision_no") in unique_column_sets("campaign_revisions")
    assert ("tenant_code",) in unique_column_sets("tenants")


def _compiled_ddl_names() -> tuple[set[str], set[str]]:
    dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    constraint_names: set[str] = set()
    index_names: set[str] = set()
    for table in Base.metadata.sorted_tables:
        if table.name not in CP1_TABLES:
            continue
        ddl = str(CreateTable(table).compile(dialect=dialect))
        constraint_names.update(re.findall(r"CONSTRAINT (\w+)", ddl))
        for index in table.indexes:
            rendered = str(CreateIndex(index).compile(dialect=dialect))
            match = re.search(r"INDEX (\w+)", rendered)
            assert match
            index_names.add(match.group(1))
    return constraint_names, index_names


def test_migration_sql_matches_model_constraints_and_indexes(upgrade_sql: str) -> None:
    constraint_names, index_names = _compiled_ddl_names()
    assert len(constraint_names) > 80
    for name in sorted(constraint_names | index_names):
        assert name in upgrade_sql, f"{name} declared in models but missing from m001 SQL"
    assert "fk_campaigns_active_revision_id_campaign_revisions" in upgrade_sql
    assert "FOREIGN KEY(tenant_id, campaign_id, active_revision_id)" in upgrade_sql
    assert (
        "FOREIGN KEY(tenant_id, campaign_revision_id) REFERENCES campaign_revisions (tenant_id, revision_id)"
        in upgrade_sql
    )
    assert "swm_prevent_tenant_code_change" in upgrade_sql
    assert "swm_radius_reader" in upgrade_sql
    assert re.search(r"priority DESC, activated_at DESC", upgrade_sql)
    assert re.search(r"WHERE is_default IS TRUE", upgrade_sql)


def test_state_check_constraints_cover_portal_attempts_and_session_separation() -> None:
    portal = Base.metadata.tables["portal_attempts"]
    sessions = Base.metadata.tables["network_sessions"]
    portal_checks = {
        str(c.name).removeprefix("ck_portal_attempts_"): str(c.sqltext)
        for c in portal.constraints
        if isinstance(c, CheckConstraint) and c.name
    }
    session_checks = {
        str(c.name).removeprefix("ck_network_sessions_"): str(c.sqltext)
        for c in sessions.constraints
        if isinstance(c, CheckConstraint) and c.name
    }

    for status in PortalAttemptStatus:
        assert f"'{status.value}'" in portal_checks["status_valid"]
    assert "GRANT_INITIATED" in portal_checks["grant_initiated_requires_ts"]
    # lifecycle_state and observation_state are separate columns with separate CHECKs (INV-1)
    assert "lifecycle_state_valid" in session_checks
    assert "observation_state_valid" in session_checks
    assert "lifecycle_state" not in session_checks["observation_state_valid"]
    for state in SessionLifecycleState:
        assert f"'{state.value}'" in session_checks["lifecycle_state_valid"]
    for expected in (
        "pending_has_no_timestamps",
        "active_has_started_only",
        "ended_has_valid_range",
        "failed_never_started",
    ):
        assert expected in session_checks


def test_transition_maps_match_sdd_state_machines(upgrade_sql: str) -> None:
    for terminal in (
        PortalAttemptStatus.DECLINED,
        PortalAttemptStatus.GRANT_INITIATED,
        PortalAttemptStatus.EXPIRED,
        PortalAttemptStatus.ERROR,
    ):
        assert PORTAL_ATTEMPT_ALLOWED_TRANSITIONS[terminal] == frozenset()
    assert PORTAL_ATTEMPT_ALLOWED_TRANSITIONS[PortalAttemptStatus.RENDERED] == frozenset(
        {
            PortalAttemptStatus.CONSENTED,
            PortalAttemptStatus.DECLINED,
            PortalAttemptStatus.EXPIRED,
            PortalAttemptStatus.ERROR,
        }
    )
    # PENDING never jumps to ENDED, and GRANT_INITIATED never maps to ACTIVE (INV-1)
    assert (
        SessionLifecycleState.ENDED
        not in SESSION_LIFECYCLE_ALLOWED_TRANSITIONS[SessionLifecycleState.PENDING]
    )
    assert "swm_enforce_portal_attempt_transition" in upgrade_sql
    assert "swm_enforce_network_session_transition" in upgrade_sql


def test_upgrade_sql_creates_ten_tables_six_triggers_and_seed(upgrade_sql: str) -> None:
    created = set(re.findall(r"CREATE TABLE (\w+)", upgrade_sql)) - {"alembic_version"}
    assert created == CP1_TABLES
    assert len(re.findall(r"CREATE FUNCTION (\w+)", upgrade_sql)) == 7
    assert set(re.findall(r"CREATE FUNCTION (\w+)", upgrade_sql)) == EXPECTED_FUNCTIONS
    assert len(re.findall(r"CREATE TRIGGER (\w+)", upgrade_sql)) == 7
    for legacy in LEGACY_POC_TABLES:
        assert not re.search(rf"\b{legacy}\b", upgrade_sql)
    for table in ("tenants", "locations", "access_points", "campaigns", "campaign_revisions"):
        assert f"INSERT INTO {table} " in upgrade_sql
    assert "UPDATE campaigns SET active_revision_id" in upgrade_sql
    assert "INSERT INTO alembic_version" in upgrade_sql
    assert "timestamp without time zone" not in upgrade_sql.lower()


def test_downgrade_sql_drops_everything_in_reverse_order(downgrade_sql: str) -> None:
    dropped = re.findall(r"DROP TABLE (\w+)", downgrade_sql)
    assert set(dropped) == CP1_TABLES
    assert len(dropped) == 10
    assert dropped[0] == "audit_logs"
    assert dropped[-1] == "tenants"
    assert dropped.index("network_sessions") < dropped.index("portal_attempts")
    assert dropped.index("campaign_revisions") < dropped.index("campaigns")
    assert (
        set(re.findall(r"DROP FUNCTION IF EXISTS (\w+)\(\)", downgrade_sql)) == EXPECTED_FUNCTIONS
    )
    assert len(re.findall(r"DROP TRIGGER IF EXISTS (\w+)", downgrade_sql)) == 7
    assert "fk_campaigns_active_revision_id_campaign_revisions" in downgrade_sql
    assert "DELETE FROM alembic_version" in downgrade_sql


def test_seed_constants_are_synthetic_and_honest_about_ap22_capabilities() -> None:
    profile = seed_module.SEED_AP22_CAPABILITY_PROFILE
    assert seed_module.SEED_AP_VENDOR_CODE == "hpe_instant_on"
    for fn in ("discover", "provision", "readback", "disconnect_session", "apply_policy"):
        assert profile["tier2"][fn] == "UNSUPPORTED"
    assert profile["tier2"]["fetch_telemetry"] == "UNKNOWN"
    assert all(v == "SUPPORTED" for v in profile["tier1"].values())
    assert seed_module.SEED_ALLOWED_GRANT_HOSTS == ["captive-2022.aio.cloudauth.net"]
    flow = seed_module.SEED_PORTAL_FLOW_CONFIG
    assert flow["schema_version"] == "1.0"
    assert flow["redirect_after_connect"].startswith("https://")
    assert sum(1 for s in flow["steps"] if s["type"] == "button_connect") == 1
    for step in flow["steps"]:
        if step["type"] == "consent":
            assert step["doc_version_ref"] in flow["documents"]
    assert seed_module.SEED_ACTIVATED_AT.tzinfo is UTC
    blob = "\n".join(seed_sql_statements()) + json.dumps(seed_module.SEED_SSID_MAP)
    assert not re.search(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b", blob)  # no raw MAC
    assert not re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", blob)  # no IPv4
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", blob)  # no email
    assert len(seed_sql_statements()) == 6


def test_db_package_has_zero_vendor_branching_and_no_poc_names() -> None:
    vendor_branch_re = re.compile(r"\bif\s+.*vendor\s*==")
    for py_file in DB_PACKAGE_DIR.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        assert not vendor_branch_re.search(content), py_file
        for legacy in LEGACY_POC_TABLES:
            assert not re.search(rf"\b{legacy}\b", content), (py_file, legacy)


def test_normalize_async_database_url() -> None:
    expected = "postgresql+asyncpg://u:p@h:5432/d"
    for source in (
        "postgresql://u:p@h:5432/d",
        "postgresql+psycopg://u:p@h:5432/d",
        "postgresql+psycopg2://u:p@h:5432/d",
        expected,
    ):
        assert normalize_async_database_url(source) == expected
    with pytest.raises(ValueError, match="PostgreSQL"):
        normalize_async_database_url("sqlite:///x.db")


def test_alembic_offline_requires_no_credentials_in_repo() -> None:
    ini = (BACKEND_DIR / "alembic.ini").read_text(encoding="utf-8")
    assert re.search(r"^sqlalchemy\.url\s*=\s*$", ini, flags=re.MULTILINE)
    assert "password" not in ini.lower()


# ---------------------------------------------------------------------------
# Live PostgreSQL 16 tests
# ---------------------------------------------------------------------------

_LIVE_URL = os.environ.get("SWM_TEST_DATABASE_URL", "").strip()

live_pg = pytest.mark.skipif(
    not _LIVE_URL,
    reason=(
        "SWM_TEST_DATABASE_URL not set: live PostgreSQL 16 upgrade/downgrade/upgrade tests skipped. "
        "Point it at a dedicated empty *test* database (e.g. docker run postgres:16)."
    ),
)


class Db:
    """Tiny async helper around a null-pool engine."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def fetch(self, sql: str | TextClause, **params: Any) -> list[Any]:
        statement = text(sql) if isinstance(sql, str) else sql
        async with self.engine.connect() as conn:
            return list((await conn.execute(statement, params)).all())

    async def scalar(self, sql: str, **params: Any) -> Any:
        rows = await self.fetch(sql, **params)
        return rows[0][0] if rows else None

    async def execute(self, sql: str, **params: Any) -> int:
        async with self.engine.begin() as conn:
            return (await conn.execute(text(sql), params)).rowcount

    async def fails(self, sql: str, *, match: str | None = None, **params: Any) -> None:
        with pytest.raises(DBAPIError) as excinfo:
            async with self.engine.begin() as conn:
                await conn.execute(text(sql), params)
        if match is not None:
            assert match in str(excinfo.value), str(excinfo.value)

    async def migrate(self, action: str, target: str) -> None:
        cfg = _alembic_config()
        async with self.engine.begin() as conn:

            def _apply(sync_conn: Any) -> None:
                cfg.attributes["connection"] = sync_conn
                if action == "upgrade":
                    command.upgrade(cfg, target)
                else:
                    command.downgrade(cfg, target)

            await conn.run_sync(_apply)


def _run_live[T](coro_factory: Callable[[Db], Awaitable[T]], *, migrate_first: bool = True) -> T:
    url = _LIVE_URL
    database = url.rsplit("/", 1)[-1].split("?", 1)[0]
    if "test" not in database.lower():
        pytest.fail(
            f"Refusing destructive live test on database {database!r}: name must contain 'test'."
        )

    async def _main() -> T:
        engine = create_async_engine_from_url(url, use_null_pool=True)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
                await conn.execute(text("CREATE SCHEMA public"))
            db = Db(engine)
            if migrate_first:
                await db.migrate("upgrade", "m001_cp1_foundation")
            return await coro_factory(db)
        finally:
            await engine.dispose()

    return asyncio.run(_main())


async def _user_tables(db: Db) -> set[str]:
    rows = await db.fetch(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
    )
    return {r[0] for r in rows} - {"alembic_version"}


async def _functions(db: Db) -> set[str]:
    rows = await db.fetch("SELECT proname FROM pg_proc WHERE proname LIKE 'swm\\_%'")
    return {r[0] for r in rows}


async def _make_attempt(
    db: Db,
    *,
    status: str = "INIT",
    tenant_id: uuid.UUID = SEED_TENANT_ID,
) -> uuid.UUID:
    attempt_id = uuid.uuid4()
    await db.execute(
        "INSERT INTO portal_attempts (attempt_id, tenant_id, ap_id, campaign_revision_id, "
        "token_hash, status, client_mac_hash, expires_at, correlation_id) VALUES "
        "(:a, :t, :ap, :rev, :th, :st, 'v1:synthetic-mac-hash', "
        "now() + interval '5 minutes', 'corr-test')",
        a=attempt_id,
        t=tenant_id,
        ap=SEED_AP22_ID,
        rev=SEED_DEFAULT_REVISION_ID,
        th=uuid.uuid4().hex + uuid.uuid4().hex,
        st=status,
    )
    return attempt_id


@live_pg
def test_live_upgrade_downgrade_upgrade_cycle() -> None:
    async def scenario(db: Db) -> None:
        assert int(await db.scalar("SHOW server_version_num")) >= 160000  # PostgreSQL 16+
        assert await db.scalar("SHOW timezone") == "UTC"

        async def assert_upgraded() -> None:
            assert await _user_tables(db) == CP1_TABLES
            assert await _functions(db) == EXPECTED_FUNCTIONS
            assert await db.scalar("SELECT version_num FROM alembic_version") == (
                "m001_cp1_foundation"
            )
            indexes = {
                r[0]
                for r in await db.fetch(
                    "SELECT indexname FROM pg_indexes WHERE schemaname='public'"
                )
            }
            _, expected_indexes = _compiled_ddl_names()
            assert expected_indexes <= indexes
            assert await db.scalar("SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal") == 7
            ts_cols = await db.fetch(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema='public' AND data_type = 'timestamp without time zone'"
            )
            assert ts_cols == []

        await assert_upgraded()
        await db.migrate("downgrade", "base")
        assert await _user_tables(db) == set()
        assert await _functions(db) == set()
        assert await db.scalar("SELECT count(*) FROM alembic_version") == 0
        await db.migrate("upgrade", "m001_cp1_foundation")
        await assert_upgraded()
        assert await db.scalar("SELECT count(*) FROM tenants") == 1

    _run_live(scenario, migrate_first=True)


@live_pg
def test_live_seed_is_complete_and_idempotent() -> None:
    async def scenario(db: Db) -> None:
        for table, expected in (
            ("tenants", 1),
            ("locations", 1),
            ("access_points", 1),
            ("campaigns", 1),
            ("campaign_revisions", 1),
        ):
            assert await db.scalar(f"SELECT count(*) FROM {table}") == expected

        factory = create_session_factory(db.engine)
        async with factory() as session:
            tenant = await session.get(Tenant, SEED_TENANT_ID)
            location = await session.get(Location, SEED_LOCATION_ID)
            ap = await session.get(AccessPoint, SEED_AP22_ID)
            campaign = await session.get(Campaign, SEED_DEFAULT_CAMPAIGN_ID)
            revision = await session.get(CampaignRevision, SEED_DEFAULT_REVISION_ID)
            assert tenant and location and ap and campaign and revision
            assert tenant.tenant_code == "ctin-lab-tenant"
            assert tenant.created_at.tzinfo is not None
            assert tenant.created_at.utcoffset() == timedelta(0)
            assert location.tenant_id == tenant.tenant_id
            assert ap.vendor_code == "hpe_instant_on"
            assert ap.capability_profile_json["tier2"]["provision"] == "UNSUPPORTED"
            assert ap.allowed_grant_hosts_json == ["captive-2022.aio.cloudauth.net"]
            assert campaign.is_default is True
            assert campaign.active_revision_id == revision.revision_id
            assert revision.status == "PUBLISHED"
            assert revision.activated_at == seed_module.SEED_ACTIVATED_AT
            assert revision.policy_config["session_timeout_s"] == 900

            await seed_cp1_foundation(session)
            await session.commit()
        for table in ("tenants", "locations", "access_points", "campaigns", "campaign_revisions"):
            assert await db.scalar(f"SELECT count(*) FROM {table}") == 1

    _run_live(scenario)


@live_pg
def test_live_portal_attempt_state_machine_and_replay_protection() -> None:
    async def scenario(db: Db) -> None:
        attempt = await _make_attempt(db)
        assert (
            await db.execute(
                "UPDATE portal_attempts SET status='RENDERED' WHERE attempt_id=:a", a=attempt
            )
            == 1
        )
        consume = (
            "UPDATE portal_attempts SET status='CONSENTED', consented_at=now() "
            "WHERE attempt_id=:a AND status='RENDERED' AND expires_at > now()"
        )
        assert await db.execute(consume, a=attempt) == 1  # first request wins
        assert await db.execute(consume, a=attempt) == 0  # replay -> rowcount 0 (Fail-Closed)

        await db.fails(
            "UPDATE portal_attempts SET status='RENDERED', consented_at=NULL WHERE attempt_id=:a",
            match="invalid status transition",
            a=attempt,
        )
        await db.fails(
            "UPDATE portal_attempts SET status='GRANT_INITIATED' WHERE attempt_id=:a",
            a=attempt,
        )  # CHECK: GRANT_INITIATED requires grant_initiated_at
        assert (
            await db.execute(
                "UPDATE portal_attempts SET status='GRANT_INITIATED', grant_initiated_at=now() "
                "WHERE attempt_id=:a",
                a=attempt,
            )
            == 1
        )
        await db.fails(
            "UPDATE portal_attempts SET status='ERROR' WHERE attempt_id=:a",
            match="invalid status transition",
            a=attempt,
        )  # terminal

        skipped = await _make_attempt(db)
        await db.fails(
            "UPDATE portal_attempts SET status='CONSENTED', consented_at=now() WHERE attempt_id=:a",
            match="invalid status transition",
            a=skipped,
        )  # INIT -> CONSENTED skips RENDERED
        await db.fails(
            "INSERT INTO portal_attempts (attempt_id, tenant_id, ap_id, campaign_revision_id, "
            "token_hash, client_mac_hash, expires_at, correlation_id, created_at) VALUES "
            "(gen_random_uuid(), :t, :ap, :rev, 'x', 'h', now() - interval '1 minute', 'c', now())",
            t=SEED_TENANT_ID,
            ap=SEED_AP22_ID,
            rev=SEED_DEFAULT_REVISION_ID,
        )  # expires_at <= created_at
        # unique token_hash
        token = uuid.uuid4().hex
        insert = (
            "INSERT INTO portal_attempts (tenant_id, ap_id, campaign_revision_id, token_hash, "
            "client_mac_hash, expires_at, correlation_id) VALUES "
            "(:t, :ap, :rev, :th, 'h', now() + interval '1 minute', 'c')"
        )
        params: dict[str, Any] = {
            "t": SEED_TENANT_ID,
            "ap": SEED_AP22_ID,
            "rev": SEED_DEFAULT_REVISION_ID,
            "th": token,
        }
        await db.execute(insert, **params)
        await db.fails(insert, **params)

        # Cross-tenant AP binding is rejected by the composite FK (tenant isolation)
        other_tenant = uuid.uuid4()
        await db.execute(
            "INSERT INTO tenants (tenant_id, tenant_code, name) VALUES (:t, 'other-tenant', 'Other')",
            t=other_tenant,
        )
        await db.fails(
            "INSERT INTO portal_attempts (tenant_id, ap_id, campaign_revision_id, token_hash, "
            "client_mac_hash, expires_at, correlation_id) VALUES "
            "(:t, :ap, :rev, :th, 'h', now() + interval '1 minute', 'c')",
            t=other_tenant,
            ap=SEED_AP22_ID,
            rev=SEED_DEFAULT_REVISION_ID,
            th=uuid.uuid4().hex,
        )

    _run_live(scenario)


@live_pg
def test_live_network_session_lifecycle_and_observation_are_independent() -> None:
    async def scenario(db: Db) -> None:
        attempt = await _make_attempt(db)
        await db.execute(
            "UPDATE portal_attempts SET status='RENDERED' WHERE attempt_id=:a", a=attempt
        )
        await db.execute(
            "UPDATE portal_attempts SET status='CONSENTED', consented_at=now() WHERE attempt_id=:a",
            a=attempt,
        )
        await db.execute(
            "UPDATE portal_attempts SET status='GRANT_INITIATED', grant_initiated_at=now() "
            "WHERE attempt_id=:a",
            a=attempt,
        )
        session_id = uuid.uuid4()
        await db.execute(
            "INSERT INTO network_sessions (session_id, tenant_id, attempt_id, ap_id) "
            "VALUES (:s, :t, :a, :ap)",
            s=session_id,
            t=SEED_TENANT_ID,
            a=attempt,
            ap=SEED_AP22_ID,
        )
        row = (await db.fetch("SELECT lifecycle_state, observation_state FROM network_sessions"))[0]
        assert tuple(row) == ("PENDING", "UNKNOWN")  # GRANT_INITIATED never implies ACTIVE (INV-1)

        # observation_state changes without touching lifecycle_state
        await db.execute(
            "UPDATE network_sessions SET observation_state='STALE' WHERE session_id=:s",
            s=session_id,
        )
        row = (await db.fetch("SELECT lifecycle_state, observation_state FROM network_sessions"))[0]
        assert tuple(row) == ("PENDING", "STALE")

        await db.fails(
            "UPDATE network_sessions SET lifecycle_state='ACTIVE' WHERE session_id=:s",
            s=session_id,
        )  # ACTIVE requires started_at
        await db.fails(
            "UPDATE network_sessions SET lifecycle_state='ENDED', started_at=now(), ended_at=now() "
            "WHERE session_id=:s",
            match="invalid lifecycle_state transition",
            s=session_id,
        )  # PENDING -> ENDED forbidden
        assert (
            await db.execute(
                "UPDATE network_sessions SET lifecycle_state='ACTIVE', started_at=now(), "
                "observation_state='FRESH' WHERE session_id=:s",
                s=session_id,
            )
            == 1
        )
        await db.fails(
            "UPDATE network_sessions SET lifecycle_state='PENDING', started_at=NULL "
            "WHERE session_id=:s",
            match="invalid lifecycle_state transition",
            s=session_id,
        )
        await db.fails(
            "UPDATE network_sessions SET lifecycle_state='ENDED', "
            "ended_at = started_at - interval '1 second' WHERE session_id=:s",
            s=session_id,
        )
        assert (
            await db.execute(
                "UPDATE network_sessions SET lifecycle_state='ENDED', ended_at=now() + interval '1 second', "
                "observation_state='STALE' WHERE session_id=:s",
                s=session_id,
            )
            == 1
        )
        await db.fails(
            "UPDATE network_sessions SET lifecycle_state='ACTIVE', ended_at=NULL WHERE session_id=:s",
            match="invalid lifecycle_state transition",
            s=session_id,
        )
        await db.fails(
            "INSERT INTO network_sessions (tenant_id, attempt_id, ap_id) VALUES (:t, :a, :ap)",
            t=SEED_TENANT_ID,
            a=attempt,
            ap=SEED_AP22_ID,
        )  # 1 attempt -> at most 1 session
        await db.fails(
            "UPDATE network_sessions SET observation_state='BOGUS' WHERE session_id=:s",
            s=session_id,
        )

        # accounting dedupe + matched requires session
        base = (
            "INSERT INTO accounting_events (tenant_id, session_id, source_event_id, type, "
            "occurred_at, match_status) VALUES (:t, :s, :e, 'START', now(), :m)"
        )
        await db.execute(base, t=SEED_TENANT_ID, s=session_id, e="evt-1", m="MATCHED")
        await db.fails(base, t=SEED_TENANT_ID, s=session_id, e="evt-1", m="MATCHED")
        await db.fails(base, t=SEED_TENANT_ID, s=None, e="evt-2", m="MATCHED")

    _run_live(scenario)


@live_pg
def test_live_integrity_triggers_and_append_only_audit() -> None:
    async def scenario(db: Db) -> None:
        # exactly one default campaign per tenant
        await db.fails(
            "INSERT INTO campaigns (tenant_id, name, is_default) VALUES (:t, 'Second Default', true)",
            t=SEED_TENANT_ID,
        )
        await db.execute(
            "INSERT INTO campaigns (tenant_id, name, is_default) VALUES (:t, 'Promo', false)",
            t=SEED_TENANT_ID,
        )

        # location tree: self parent, cycle
        child = uuid.uuid4()
        await db.execute(
            "INSERT INTO locations (location_id, tenant_id, parent_id, location_code, name, type) "
            "VALUES (:c, :t, :p, 'floor-1', 'Floor 1', 'FLOOR')",
            c=child,
            t=SEED_TENANT_ID,
            p=SEED_LOCATION_ID,
        )
        await db.fails("UPDATE locations SET parent_id = location_id WHERE location_id=:c", c=child)
        await db.fails(
            "UPDATE locations SET parent_id=:c WHERE location_id=:root",
            match="parent cycle",
            c=child,
            root=SEED_LOCATION_ID,
        )

        # allowed grant hosts: bare https hostnames only
        insert_ap = (
            "INSERT INTO access_points (tenant_id, location_id, vendor_code, ap_identifier, "
            "allowed_grant_hosts_json) VALUES (:t, :l, 'mock', :i, CAST(:h AS jsonb))"
        )
        for index, bad in enumerate(
            [
                '["http://captive.example.net"]',
                '["*.example.net"]',
                '["example.net/path"]',
                "[1]",
                '["Bad Host"]',
            ]
        ):
            await db.fails(
                insert_ap,
                match="allowed_grant_hosts_json",
                t=SEED_TENANT_ID,
                l=SEED_LOCATION_ID,
                i=f"bad-{index}",
                h=bad,
            )
        await db.execute(
            insert_ap, t=SEED_TENANT_ID, l=SEED_LOCATION_ID, i="good-1", h='["captive.example.net"]'
        )

        # PUBLISHED revision is immutable except PUBLISHED -> SUPERSEDED
        await db.fails(
            "UPDATE campaign_revisions SET portal_flow_config = '{}'::jsonb WHERE revision_id=:r",
            match="immutable",
            r=SEED_DEFAULT_REVISION_ID,
        )
        await db.fails(
            "UPDATE campaign_revisions SET status='DRAFT' WHERE revision_id=:r",
            match="immutable",
            r=SEED_DEFAULT_REVISION_ID,
        )
        assert (
            await db.execute(
                "UPDATE campaign_revisions SET status='SUPERSEDED' WHERE revision_id=:r",
                r=SEED_DEFAULT_REVISION_ID,
            )
            == 1
        )
        await db.fails(
            "UPDATE campaign_revisions SET priority = 5 WHERE revision_id=:r",
            match="immutable",
            r=SEED_DEFAULT_REVISION_ID,
        )
        await db.fails(
            "INSERT INTO campaign_revisions (tenant_id, campaign_id, revision_no, status) "
            "VALUES (:t, :c, 2, 'PUBLISHED')",
            t=SEED_TENANT_ID,
            c=SEED_DEFAULT_CAMPAIGN_ID,
        )  # PUBLISHED requires activated_at

        # audit_logs is append-only
        await db.execute(
            "INSERT INTO audit_logs (tenant_id, actor_id, action, resource_type, outcome, detail) "
            "VALUES (:t, 'system', 'seed.verify', 'tenant', 'SUCCESS', '{}'::jsonb)",
            t=SEED_TENANT_ID,
        )
        await db.fails("UPDATE audit_logs SET action='tamper'", match="append-only")
        await db.fails("DELETE FROM audit_logs", match="append-only")
        await db.fails(
            "INSERT INTO audit_logs (actor_id, action, resource_type, outcome) "
            "VALUES ('system', 'x', 'y', 'MAYBE')"
        )

        # analytics dedupe + enums
        ev = (
            "INSERT INTO analytics_events (tenant_id, source, source_event_id, event_type, "
            "occurred_at, campaign_revision_id, location_id, ap_id) "
            "VALUES (:t, 'SERVER', :e, :ty, now(), :r, :l, :ap)"
        )
        common: dict[str, Any] = {
            "t": SEED_TENANT_ID,
            "r": SEED_DEFAULT_REVISION_ID,
            "l": SEED_LOCATION_ID,
            "ap": SEED_AP22_ID,
        }
        await db.execute(ev, e="e1", ty="PORTAL_STARTED", **common)
        await db.fails(ev, e="e1", ty="PORTAL_STARTED", **common)
        await db.fails(ev, e="e2", ty="NOT_AN_EVENT", **common)

    _run_live(scenario)


@live_pg
def test_live_cross_tenant_fks_tenant_code_immutability_and_radius_reader() -> None:
    async def scenario(db: Db) -> None:
        # Ensure swm_radius_reader exists before upgrade so m001's conditional GRANT applies.
        await db.execute(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'swm_radius_reader') THEN "
            "CREATE ROLE swm_radius_reader NOLOGIN; "
            "END IF; END $$"
        )
        await db.migrate("upgrade", "m001_cp1_foundation")

        # 1. tenants.tenant_code is immutable (05 §2.1)
        await db.fails(
            "UPDATE tenants SET tenant_code = 'changed' WHERE tenant_id = :t",
            match="immutable",
            t=SEED_TENANT_ID,
        )

        # 2. Cross-tenant FK rejections across campaigns, portal_attempts, analytics_events
        other_tenant = uuid.uuid4()
        other_campaign = uuid.uuid4()
        other_revision = uuid.uuid4()
        await db.execute(
            "INSERT INTO tenants (tenant_id, tenant_code, name) VALUES (:t, 'other-t', 'Other')",
            t=other_tenant,
        )
        await db.execute(
            "INSERT INTO campaigns (campaign_id, tenant_id, name, is_default, status) "
            "VALUES (:c, :t, 'Other Default', true, 'ACTIVE')",
            c=other_campaign,
            t=other_tenant,
        )
        await db.execute(
            "INSERT INTO campaign_revisions "
            "(revision_id, tenant_id, campaign_id, revision_no, activated_at, status) "
            "VALUES (:r, :t, :c, 1, now(), 'PUBLISHED')",
            r=other_revision,
            t=other_tenant,
            c=other_campaign,
        )

        # Cross-tenant campaign_revision_id on portal_attempts
        await db.fails(
            "INSERT INTO portal_attempts "
            "(tenant_id, ap_id, campaign_revision_id, token_hash, client_mac_hash, "
            "expires_at, correlation_id) "
            "VALUES (:t, :ap, :rev, :th, 'h', now() + interval '5 minutes', 'corr-fk')",
            t=SEED_TENANT_ID,
            ap=SEED_AP22_ID,
            rev=other_revision,
            th=uuid.uuid4().hex,
        )

        # Cross-tenant active_revision_id on campaigns
        await db.fails(
            "UPDATE campaigns SET active_revision_id = :rev WHERE campaign_id = :c",
            rev=other_revision,
            c=SEED_DEFAULT_CAMPAIGN_ID,
        )

        # Same-tenant but different-campaign active_revision_id on campaigns
        second_campaign = uuid.uuid4()
        await db.execute(
            "INSERT INTO campaigns (campaign_id, tenant_id, name, is_default, status) "
            "VALUES (:c, :t, 'Second Campaign', false, 'ACTIVE')",
            c=second_campaign,
            t=SEED_TENANT_ID,
        )
        await db.fails(
            "UPDATE campaigns SET active_revision_id = :rev WHERE campaign_id = :c",
            rev=SEED_DEFAULT_REVISION_ID,
            c=second_campaign,
        )

        # Cross-tenant attempt_id on analytics_events
        seed_attempt = await _make_attempt(db)
        await db.fails(
            "INSERT INTO analytics_events "
            "(tenant_id, source, source_event_id, event_type, occurred_at, attempt_id) "
            "VALUES (:t, 'SERVER', 'cross-ev-1', 'PORTAL_STARTED', now(), :a)",
            t=other_tenant,
            a=seed_attempt,
        )

        # 3. swm_radius_reader least-privilege: SELECT allowed on 3 AAA tables only
        async with db.engine.begin() as conn:
            await conn.execute(text("SET LOCAL ROLE swm_radius_reader"))
            for allowed_table in ("portal_attempts", "network_sessions", "campaign_revisions"):
                await conn.execute(text(f"SELECT count(*) FROM {allowed_table}"))

        for forbidden_table in ("audit_logs", "analytics_events"):
            with pytest.raises(DBAPIError, match="permission denied"):
                async with db.engine.begin() as conn:
                    await conn.execute(text("SET LOCAL ROLE swm_radius_reader"))
                    await conn.execute(text(f"SELECT count(*) FROM {forbidden_table}"))

    _run_live(scenario, migrate_first=False)


def test_live_database_url_helper_is_not_leaking_credentials() -> None:
    # Guard: the module must never embed a concrete connection string.
    source = Path(__file__).read_text(encoding="utf-8")
    cleaned = source.replace("<pass>", "").replace("u:p@h:5432/d", "")
    assert not re.search(r"postgresql\+asyncpg://[^<\s'\"]+:[^<\s'\"@]+@", cleaned)
