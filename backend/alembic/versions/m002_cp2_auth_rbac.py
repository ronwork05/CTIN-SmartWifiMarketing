"""m002_cp2_auth_rbac: users, roles, memberships, integrity triggers, and CP2 role seeds.

Revision ID: m002_cp2_auth_rbac
Revises: m001_cp1_foundation
Create Date: 2026-12-30 00:00:00+00:00

Planning/05 §2.1 & §2.8, ADR-013. Additive migration with clean downgrade().
Lab Admin account is seeded strictly from env/secret file during online upgrades
and is never hardcoded or emitted into offline ``--sql`` output.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql as pg

from swm.db.seed_cp2 import (
    cp2_role_seed_sql_statements,
    resolve_lab_admin_seed_from_env,
    seed_cp2_lab_admin_sync,
)

revision: str = "m002_cp2_auth_rbac"
down_revision: str | None = "m001_cp1_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NOW = sa.text("now()")
_UUID_DEFAULT = sa.text("gen_random_uuid()")

# Creation order; dropped in reverse order on downgrade.
_TABLES = (
    "users",
    "roles",
    "memberships",
)

# (trigger name, table, function name, trigger timing/event)
_TRIGGERS = (
    (
        "trg_memberships_validate_roles",
        "memberships",
        "swm_validate_membership_roles",
        "BEFORE INSERT OR UPDATE OF tenant_id, role_ids",
    ),
    (
        "trg_memberships_protect_last_admin",
        "memberships",
        "swm_prevent_last_tenant_admin_revocation",
        "BEFORE UPDATE OR DELETE",
    ),
)


def _ddl(sql: str) -> sa.DDL:
    return sa.DDL(sql)  # type: ignore[no-untyped-call]


def _in(column: str, *values: str) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _ck(table: str, name: str, sqltext: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(sqltext, name=op.f(f"ck_{table}_{name}"))


def _uq(table: str, name: str, *columns: str) -> sa.UniqueConstraint:
    return sa.UniqueConstraint(*columns, name=op.f(name))


def _fk(
    table: str,
    columns: Sequence[str],
    ref_table: str,
    ref_columns: Sequence[str],
) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        list(columns),
        [f"{ref_table}.{c}" for c in ref_columns],
        name=op.f(f"fk_{table}_{columns[0]}_{ref_table}"),
    )


def _pk(table: str, column: str) -> sa.PrimaryKeyConstraint:
    return sa.PrimaryKeyConstraint(column, name=op.f(f"pk_{table}"))


def _uuid_col(name: str, *, pk: bool = False, nullable: bool = False) -> sa.Column[Any]:
    if pk:
        return sa.Column(name, pg.UUID(as_uuid=True), nullable=False, server_default=_UUID_DEFAULT)
    return sa.Column(name, pg.UUID(as_uuid=True), nullable=nullable)


def _ts(name: str, *, nullable: bool = False, default_now: bool = False) -> sa.Column[Any]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=_NOW if default_now else None,
    )


def _row_version() -> sa.Column[Any]:
    return sa.Column("row_version", sa.Integer(), nullable=False, server_default=sa.text("1"))


_FUNCTIONS_SQL = (
    """
CREATE FUNCTION swm_validate_membership_roles() RETURNS trigger AS $$
DECLARE
  rid uuid;
BEGIN
  IF cardinality(NEW.role_ids) < 1 THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'memberships: role_ids must be non-empty';
  END IF;
  FOREACH rid IN ARRAY NEW.role_ids LOOP
    IF NOT EXISTS (
      SELECT 1 FROM roles r
      WHERE r.role_id = rid
        AND (r.tenant_id IS NULL OR r.tenant_id = NEW.tenant_id)
    ) THEN
      RAISE EXCEPTION USING ERRCODE = '23514',
        MESSAGE = 'memberships: role_id does not exist or belongs to another tenant';
    END IF;
  END LOOP;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql
""",
    """
CREATE FUNCTION swm_prevent_last_tenant_admin_revocation() RETURNS trigger AS $$
DECLARE
  old_is_admin boolean;
  new_is_admin boolean;
BEGIN
  IF OLD.status <> 'ACTIVE' THEN
    IF TG_OP = 'DELETE' THEN
      RETURN OLD;
    END IF;
    RETURN NEW;
  END IF;

  SELECT EXISTS (
    SELECT 1 FROM roles r
    WHERE r.role_id = ANY(OLD.role_ids)
      AND r.name = 'tenant_admin'
      AND (r.tenant_id IS NULL OR r.tenant_id = OLD.tenant_id)
  ) INTO old_is_admin;

  IF NOT old_is_admin THEN
    IF TG_OP = 'DELETE' THEN
      RETURN OLD;
    END IF;
    RETURN NEW;
  END IF;

  IF TG_OP = 'DELETE' THEN
    new_is_admin := false;
  ELSIF NEW.status <> 'ACTIVE' THEN
    new_is_admin := false;
  ELSE
    SELECT EXISTS (
      SELECT 1 FROM roles r
      WHERE r.role_id = ANY(NEW.role_ids)
        AND r.name = 'tenant_admin'
        AND (r.tenant_id IS NULL OR r.tenant_id = NEW.tenant_id)
    ) INTO new_is_admin;
  END IF;

  IF NOT new_is_admin AND NOT EXISTS (
    SELECT 1 FROM memberships m
    WHERE m.tenant_id = OLD.tenant_id
      AND m.membership_id <> OLD.membership_id
      AND m.status = 'ACTIVE'
      AND EXISTS (
        SELECT 1 FROM roles r
        WHERE r.role_id = ANY(m.role_ids)
          AND r.name = 'tenant_admin'
          AND (r.tenant_id IS NULL OR r.tenant_id = OLD.tenant_id)
      )
  ) THEN
    RAISE EXCEPTION USING ERRCODE = '23514',
      MESSAGE = 'memberships: cannot revoke the last active tenant_admin';
  END IF;

  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql
""",
)


def _create_tables() -> None:
    op.create_table(
        "users",
        _uuid_col("user_id", pk=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("auth_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("mfa_secret_enc", sa.Text(), nullable=True),
        _ts("last_login_at", nullable=True),
        _ts("created_at", default_now=True),
        _ts("updated_at", default_now=True),
        _row_version(),
        _pk("users", "user_id"),
        _uq("users", "uq_users_email", "email"),
        _ck(
            "users",
            "email_normalized",
            "length(btrim(email)) > 0 AND email = lower(btrim(email))",
        ),
        _ck("users", "status_valid", _in("status", "ACTIVE", "LOCKED", "DISABLED")),
        _ck("users", "auth_version_positive", "auth_version >= 1"),
        _ck("users", "row_version_positive", "row_version >= 1"),
    )
    op.create_index("uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)

    op.create_table(
        "roles",
        _uuid_col("role_id", pk=True),
        _uuid_col("tenant_id", nullable=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("description", sa.String(255), nullable=True),
        sa.Column(
            "permissions",
            pg.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("ARRAY[]::text[]"),
        ),
        _ts("created_at", default_now=True),
        _ts("updated_at", default_now=True),
        _row_version(),
        _pk("roles", "role_id"),
        _fk("roles", ["tenant_id"], "tenants", ["tenant_id"]),
        _uq("roles", "uq_roles_tenant_name", "tenant_id", "name"),
        _ck("roles", "name_not_empty", "length(btrim(name)) > 0"),
        _ck("roles", "permissions_no_nulls", "array_position(permissions, NULL) IS NULL"),
        _ck("roles", "row_version_positive", "row_version >= 1"),
    )
    op.create_index(
        "uq_roles_platform_name",
        "roles",
        ["name"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NULL"),
    )

    op.create_table(
        "memberships",
        _uuid_col("membership_id", pk=True),
        _uuid_col("tenant_id"),
        _uuid_col("user_id"),
        sa.Column("role_ids", pg.ARRAY(pg.UUID(as_uuid=True)), nullable=False),
        sa.Column(
            "location_scope",
            pg.JSONB(),
            nullable=False,
            server_default=sa.text('\'{"all": false, "location_ids": []}\'::jsonb'),
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("auth_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        _ts("created_at", default_now=True),
        _ts("updated_at", default_now=True),
        _row_version(),
        _pk("memberships", "membership_id"),
        _fk("memberships", ["tenant_id"], "tenants", ["tenant_id"]),
        _fk("memberships", ["user_id"], "users", ["user_id"]),
        _uq("memberships", "uq_memberships_tenant_user", "tenant_id", "user_id"),
        _ck("memberships", "status_valid", _in("status", "ACTIVE", "SUSPENDED", "REVOKED")),
        _ck("memberships", "role_ids_non_empty", "cardinality(role_ids) >= 1"),
        _ck("memberships", "role_ids_no_nulls", "array_position(role_ids, NULL) IS NULL"),
        _ck("memberships", "location_scope_object", "jsonb_typeof(location_scope) = 'object'"),
        _ck("memberships", "auth_version_positive", "auth_version >= 1"),
        _ck("memberships", "row_version_positive", "row_version >= 1"),
    )
    op.create_index("ix_memberships_user_id", "memberships", ["user_id"])
    op.create_index("ix_memberships_tenant_status", "memberships", ["tenant_id", "status"])


def upgrade() -> None:
    _create_tables()
    for function_sql in _FUNCTIONS_SQL:
        op.execute(_ddl(function_sql))
    for trigger_name, table, function_name, timing_event in _TRIGGERS:
        op.execute(
            _ddl(
                f"CREATE TRIGGER {trigger_name} {timing_event} ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION {function_name}()"
            )
        )
    for statement in cp2_role_seed_sql_statements():
        op.execute(_ddl(statement))

    # Never embed or evaluate secret seed values during offline SQL generation.
    if not context.is_offline_mode():
        spec = resolve_lab_admin_seed_from_env()
        if spec is not None:
            seed_cp2_lab_admin_sync(op.get_bind(), spec)


def downgrade() -> None:
    for trigger_name, table, function_name, _ in reversed(_TRIGGERS):
        op.execute(_ddl(f"DROP TRIGGER IF EXISTS {trigger_name} ON {table}"))
        op.execute(_ddl(f"DROP FUNCTION IF EXISTS {function_name}()"))
    for table in reversed(_TABLES):
        op.drop_table(table)
