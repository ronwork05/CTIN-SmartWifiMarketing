# ruff: noqa: E501
"""CP2-01 tests for Alembic migration ``m002_cp2_auth_rbac`` and env-driven seed helpers.

* Offline tests (always run): revision chain, metadata parity, offline ``--sql`` for
  ``m001 -> m002``, ``m002 -> m001``, and ``head``, trigger/function lifecycle,
  role seed checks, zero hardcoded secrets, and env seed validation.
* Live tests (optional PostgreSQL 16): run only when ``SWM_TEST_DATABASE_URL`` points
  at a dedicated empty ``*test*`` database.
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.schema import CreateIndex, CreateTable

import swm.db.models  # noqa: F401
from swm.core.auth_security import hash_password, verify_password
from swm.db.base import Base
from swm.db.seed import SEED_TENANT_ID
from swm.db.seed_cp2 import (
    SEED_LAB_ADMIN_MEMBERSHIP_ID,
    SEED_LAB_ADMIN_USER_ID,
    SEED_ROLE_NMS_OPERATOR_ID,
    SEED_ROLE_TENANT_ADMIN_ID,
    cp2_role_seed_sql_statements,
    resolve_lab_admin_seed_from_env,
    seed_cp2_auth_rbac,
)
from swm.db.session import create_async_engine_from_url, create_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
MIGRATION_FILE = BACKEND_DIR / "alembic" / "versions" / "m002_cp2_auth_rbac.py"
SEED_FILE = BACKEND_DIR / "src" / "swm" / "db" / "seed_cp2.py"

REV_M001 = "m001_cp1_foundation"
REV_M002 = "m002_cp2_auth_rbac"
CP2_AUTH_TABLES = {"users", "roles", "memberships"}
LEGACY_POC_TABLES = ("projects", "deployment_sites", "portal_sessions", "audit_events")
EXPECTED_FUNCTIONS = {
    "swm_validate_membership_roles",
    "swm_prevent_last_tenant_admin_revocation",
}
EXPECTED_TRIGGERS = {
    "trg_memberships_validate_roles",
    "trg_memberships_protect_last_admin",
}


def _alembic_config() -> Config:
    return Config(str(BACKEND_DIR / "alembic.ini"))


def _offline_sql(fn: Callable[[Config], None]) -> str:
    buffer = io.StringIO()
    cfg = _alembic_config()
    cfg.output_buffer = buffer
    fn(cfg)
    return buffer.getvalue()


@pytest.fixture(scope="module")
def m002_upgrade_sql() -> str:
    return _offline_sql(lambda cfg: command.upgrade(cfg, f"{REV_M001}:{REV_M002}", sql=True))


@pytest.fixture(scope="module")
def m002_downgrade_sql() -> str:
    return _offline_sql(lambda cfg: command.downgrade(cfg, f"{REV_M002}:{REV_M001}", sql=True))


@pytest.fixture(scope="module")
def full_head_upgrade_sql() -> str:
    return _offline_sql(lambda cfg: command.upgrade(cfg, "head", sql=True))


def test_revision_chain_inherits_from_m001() -> None:
    script = ScriptDirectory.from_config(_alembic_config())
    rev = script.get_revision("m002_cp2_auth_rbac")
    assert rev is not None
    assert rev.revision == "m002_cp2_auth_rbac"
    assert rev.down_revision == "m001_cp1_foundation"
    assert script.get_heads() == ["m002_cp2_auth_rbac"]


def _compiled_cp2_ddl_names() -> tuple[set[str], set[str]]:
    dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    constraint_names: set[str] = set()
    index_names: set[str] = set()
    for table in Base.metadata.sorted_tables:
        if table.name not in CP2_AUTH_TABLES:
            continue
        ddl = str(CreateTable(table).compile(dialect=dialect))
        constraint_names.update(re.findall(r"CONSTRAINT (\w+)", ddl))
        for index in table.indexes:
            rendered = str(CreateIndex(index).compile(dialect=dialect))
            match = re.search(r"INDEX (\w+)", rendered)
            assert match
            index_names.add(match.group(1))
    return constraint_names, index_names


def test_m002_upgrade_sql_matches_models_and_seeds_roles(m002_upgrade_sql: str) -> None:
    created = set(re.findall(r"CREATE TABLE (\w+)", m002_upgrade_sql))
    assert created == CP2_AUTH_TABLES

    constraint_names, index_names = _compiled_cp2_ddl_names()
    assert len(constraint_names) >= 15
    for name in sorted(constraint_names | index_names):
        assert name in m002_upgrade_sql, f"{name} missing from m002 upgrade SQL"

    assert set(re.findall(r"CREATE FUNCTION (\w+)", m002_upgrade_sql)) == EXPECTED_FUNCTIONS
    assert set(re.findall(r"CREATE TRIGGER (\w+)", m002_upgrade_sql)) == EXPECTED_TRIGGERS
    assert "timestamp without time zone" not in m002_upgrade_sql.lower()
    assert "INSERT INTO roles " in m002_upgrade_sql
    assert "'tenant_admin'" in m002_upgrade_sql
    assert "'nms_operator'" in m002_upgrade_sql
    assert "INSERT INTO users " not in m002_upgrade_sql
    assert "INSERT INTO memberships " not in m002_upgrade_sql
    assert "m002_cp2_auth_rbac" in m002_upgrade_sql
    for legacy in LEGACY_POC_TABLES:
        assert not re.search(rf"\b{legacy}\b", m002_upgrade_sql)


def test_m002_downgrade_sql_drops_reverse_order_cleanly(m002_downgrade_sql: str) -> None:
    dropped = re.findall(r"DROP TABLE (\w+)", m002_downgrade_sql)
    assert dropped == ["memberships", "roles", "users"]
    assert set(re.findall(r"DROP TRIGGER IF EXISTS (\w+)", m002_downgrade_sql)) == EXPECTED_TRIGGERS
    assert (
        set(re.findall(r"DROP FUNCTION IF EXISTS (\w+)\(\)", m002_downgrade_sql))
        == EXPECTED_FUNCTIONS
    )
    assert "m001_cp1_foundation" in m002_downgrade_sql


def test_full_head_upgrade_includes_m001_and_m002(full_head_upgrade_sql: str) -> None:
    created = set(re.findall(r"CREATE TABLE (\w+)", full_head_upgrade_sql)) - {"alembic_version"}
    assert CP2_AUTH_TABLES.issubset(created)
    assert len(created) == 13
    assert "m001_cp1_foundation" in full_head_upgrade_sql
    assert "m002_cp2_auth_rbac" in full_head_upgrade_sql


def test_migration_and_seed_contain_zero_hardcoded_secrets_or_emails() -> None:
    for path in (MIGRATION_FILE, SEED_FILE):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", source), path
        assert "$argon2id$" not in source, path
    role_sql = "\n".join(cp2_role_seed_sql_statements())
    assert len(cp2_role_seed_sql_statements()) == 2
    assert "nms.view" in role_sql
    assert "nms.manage" in role_sql
    assert "campaign.manage" in role_sql
    assert "audit.view" in role_sql


def test_resolve_lab_admin_seed_from_env_validation(tmp_path: Path) -> None:
    assert resolve_lab_admin_seed_from_env({}) is None

    # Email without password or hash -> Fail-Closed
    with pytest.raises(ValueError, match="no SWM_SEED_ADMIN_PASSWORD"):
        resolve_lab_admin_seed_from_env({"SWM_SEED_ADMIN_EMAIL": "lab-admin@example.com"})

    # Invalid email format -> Fail-Closed
    with pytest.raises(ValueError, match="valid email"):
        resolve_lab_admin_seed_from_env(
            {
                "SWM_SEED_ADMIN_EMAIL": "not-an-email",
                "SWM_SEED_ADMIN_PASSWORD": "StrongLabPassword!99",
            }
        )

    # Weak plaintext password -> Fail-Closed
    with pytest.raises(ValueError, match="at least 12"):
        resolve_lab_admin_seed_from_env(
            {
                "SWM_SEED_ADMIN_EMAIL": "lab-admin@example.com",
                "SWM_SEED_ADMIN_PASSWORD": "short",
            }
        )

    # Placeholder marker rejected outside dev/ci
    with pytest.raises(ValueError, match="forbidden default/placeholder"):
        resolve_lab_admin_seed_from_env(
            {
                "SWM_ENV": "lab",
                "SWM_SEED_ADMIN_EMAIL": "lab-admin@example.com",
                "SWM_SEED_ADMIN_PASSWORD": "changeme-please-1234",
            }
        )

    # Valid plaintext from env -> normalized email & Argon2id hash
    spec = resolve_lab_admin_seed_from_env(
        {
            "SWM_ENV": "lab",
            "SWM_SEED_ADMIN_EMAIL": "  Lab.Admin@Example.COM ",
            "SWM_SEED_ADMIN_PASSWORD": "StrongUniqueLabValue!42",
        }
    )
    assert spec is not None
    assert spec.user_id == SEED_LAB_ADMIN_USER_ID
    assert spec.membership_id == SEED_LAB_ADMIN_MEMBERSHIP_ID
    assert spec.tenant_id == SEED_TENANT_ID
    assert spec.email == "lab.admin@example.com"
    assert spec.role_ids == (SEED_ROLE_TENANT_ADMIN_ID,)
    assert spec.location_scope == {"all": True, "location_ids": []}
    assert verify_password("StrongUniqueLabValue!42", spec.password_hash)

    # Pre-hashed Argon2id PHC string accepted verbatim
    prehash = hash_password("PrehashedStrongValue!77")
    spec_hash = resolve_lab_admin_seed_from_env(
        {
            "SWM_SEED_ADMIN_EMAIL": "lab-admin@example.com",
            "SWM_SEED_ADMIN_PASSWORD_HASH": prehash,
        }
    )
    assert spec_hash is not None
    assert spec_hash.password_hash == prehash

    # Invalid pre-hash rejected
    with pytest.raises(ValueError, match="valid Argon2id PHC"):
        resolve_lab_admin_seed_from_env(
            {
                "SWM_SEED_ADMIN_EMAIL": "lab-admin@example.com",
                "SWM_SEED_ADMIN_PASSWORD_HASH": "$bcrypt$invalid",
            }
        )

    # Password file outside repo
    pw_file = tmp_path / "admin_seed_secret.txt"
    pw_file.write_text("FileBackedStrongValue!88\n", encoding="utf-8")
    spec_file = resolve_lab_admin_seed_from_env(
        {
            "SWM_ENV": "lab",
            "SWM_SEED_ADMIN_EMAIL": "lab-admin@example.com",
            "SWM_SEED_ADMIN_PASSWORD_FILE": str(pw_file),
        }
    )
    assert spec_file is not None
    assert verify_password("FileBackedStrongValue!88", spec_file.password_hash)

    # Missing file rejected
    with pytest.raises(ValueError, match="does not point to an existing file"):
        resolve_lab_admin_seed_from_env(
            {
                "SWM_SEED_ADMIN_EMAIL": "lab-admin@example.com",
                "SWM_SEED_ADMIN_PASSWORD_FILE": str(tmp_path / "missing.txt"),
            }
        )


# ---------------------------------------------------------------------------
# Optional live PostgreSQL 16 tests (skipped unless SWM_TEST_DATABASE_URL set)
# ---------------------------------------------------------------------------

_LIVE_URL = os.environ.get("SWM_TEST_DATABASE_URL", "").strip()

live_pg = pytest.mark.skipif(
    not _LIVE_URL,
    reason="SWM_TEST_DATABASE_URL not set: live PostgreSQL 16 m002 cycle skipped.",
)


def _run_live(coro_factory: Callable[[Any], Awaitable[None]]) -> None:
    database = _LIVE_URL.rsplit("/", 1)[-1].split("?", 1)[0]
    if "test" not in database.lower():
        pytest.fail(f"Refusing destructive live test on non-test DB {database!r}.")

    async def _main() -> None:
        engine = create_async_engine_from_url(_LIVE_URL, use_null_pool=True)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
                await conn.execute(text("CREATE SCHEMA public"))
            await coro_factory(engine)
        finally:
            await engine.dispose()

    asyncio.run(_main())


@live_pg
def test_live_m002_cycle_and_triggers() -> None:
    async def scenario(engine: Any) -> None:
        cfg = _alembic_config()

        async def _migrate(action: str, target: str) -> None:
            async with engine.begin() as conn:

                def _apply(sync_conn: Any) -> None:
                    cfg.attributes["connection"] = sync_conn
                    if action == "upgrade":
                        command.upgrade(cfg, target)
                    else:
                        command.downgrade(cfg, target)

                await conn.run_sync(_apply)

        await _migrate("upgrade", "m001_cp1_foundation")
        await _migrate("upgrade", "m002_cp2_auth_rbac")

        async with engine.connect() as conn:
            rev = await conn.scalar(text("SELECT version_num FROM alembic_version"))
            assert rev == "m002_cp2_auth_rbac"
            role_count = await conn.scalar(text("SELECT count(*) FROM roles"))
            assert role_count == 2

        # Seed 1 admin + verify last-admin trigger & role validation trigger
        spec = resolve_lab_admin_seed_from_env(
            {
                "SWM_ENV": "ci",
                "SWM_SEED_ADMIN_EMAIL": "lab-admin@example.com",
                "SWM_SEED_ADMIN_PASSWORD": "CiOnlyStrongValue!99",
            }
        )
        assert spec is not None
        factory = create_session_factory(engine)
        async with factory() as session:
            await seed_cp2_auth_rbac(session, lab_admin=spec)
            await session.commit()

        # Updating auth_version on the last admin must succeed
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE memberships SET auth_version = auth_version + 1 WHERE membership_id = :m"
                ),
                {"m": SEED_LAB_ADMIN_MEMBERSHIP_ID},
            )

        # Revoking or deleting the last active tenant_admin must fail
        with pytest.raises(DBAPIError, match="last active tenant_admin"):
            async with engine.begin() as conn:
                await conn.execute(
                    text("UPDATE memberships SET status = 'REVOKED' WHERE membership_id = :m"),
                    {"m": SEED_LAB_ADMIN_MEMBERSHIP_ID},
                )

        with pytest.raises(DBAPIError, match="last active tenant_admin"):
            async with engine.begin() as conn:
                await conn.execute(
                    text("UPDATE memberships SET role_ids = :r WHERE membership_id = :m"),
                    {"r": [SEED_ROLE_NMS_OPERATOR_ID], "m": SEED_LAB_ADMIN_MEMBERSHIP_ID},
                )

        # Assigning a non-existent role_id must fail (retain tenant_admin so
        # trg_memberships_protect_last_admin passes and trg_memberships_validate_roles fires)
        with pytest.raises(DBAPIError, match="role_id does not exist"):
            async with engine.begin() as conn:
                await conn.execute(
                    text("UPDATE memberships SET role_ids = :r WHERE membership_id = :m"),
                    {
                        "r": [SEED_ROLE_TENANT_ADMIN_ID, uuid.uuid4()],
                        "m": SEED_LAB_ADMIN_MEMBERSHIP_ID,
                    },
                )

        # Clean downgrade -> m001 -> upgrade -> m002
        await _migrate("downgrade", "m001_cp1_foundation")
        async with engine.connect() as conn:
            assert (
                await conn.scalar(text("SELECT version_num FROM alembic_version"))
                == "m001_cp1_foundation"
            )
        await _migrate("upgrade", "m002_cp2_auth_rbac")
        async with engine.connect() as conn:
            assert (
                await conn.scalar(text("SELECT version_num FROM alembic_version"))
                == "m002_cp2_auth_rbac"
            )

    _run_live(scenario)
