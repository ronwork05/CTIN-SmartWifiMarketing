# ruff: noqa: S608  (DDL assembled from module constants only)
"""m001_cp1_foundation: 10 CP1 tables, indexes, CHECKs, state triggers and synthetic seed.

Revision ID: m001_cp1_foundation
Revises:
Create Date: 2026-12-17 00:00:00+00:00

Planning/05 §2.7-2.8, ADR-010. Legacy PoC table names are never created.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

from swm.db.seed import seed_sql_statements

revision: str = "m001_cp1_foundation"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NOW = sa.text("now()")
_UUID_DEFAULT = sa.text("gen_random_uuid()")
_EMPTY_OBJECT = sa.text("'{}'::jsonb")

# Tables in dependency (creation) order; dropped in reverse order on downgrade.
_TABLES = (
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
)

# (trigger name, table, function name)
_TRIGGERS = (
    ("trg_tenants_immutable_code", "tenants", "swm_prevent_tenant_code_change"),
    ("trg_locations_prevent_cycle", "locations", "swm_prevent_location_cycle"),
    ("trg_access_points_validate_hosts", "access_points", "swm_validate_ap_allowed_grant_hosts"),
    (
        "trg_campaign_revisions_immutable",
        "campaign_revisions",
        "swm_enforce_campaign_revision_immutability",
    ),
    (
        "trg_portal_attempts_transition",
        "portal_attempts",
        "swm_enforce_portal_attempt_transition",
    ),
    (
        "trg_network_sessions_transition",
        "network_sessions",
        "swm_enforce_network_session_transition",
    ),
    ("trg_audit_logs_append_only", "audit_logs", "swm_prevent_audit_logs_mutation"),
)


def _ddl(sql: str) -> sa.DDL:
    return sa.DDL(sql)  # type: ignore[no-untyped-call]


def _in(column: str, *values: str) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _ck(table: str, name: str, sqltext: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(sqltext, name=op.f(f"ck_{table}_{name}"))


def _uq(table: str, name: str, *columns: str) -> sa.UniqueConstraint:
    return sa.UniqueConstraint(*columns, name=op.f(name or f"uq_{table}_{columns[0]}"))


def _fk(
    table: str,
    columns: Sequence[str],
    ref_table: str,
    ref_columns: Sequence[str],
    **kw: Any,
) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        list(columns),
        [f"{ref_table}.{c}" for c in ref_columns],
        name=op.f(f"fk_{table}_{columns[0]}_{ref_table}"),
        **kw,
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


def _jsonb(name: str, default: sa.TextClause | None = _EMPTY_OBJECT) -> sa.Column[Any]:
    return sa.Column(name, pg.JSONB(), nullable=False, server_default=default)


def _row_version() -> sa.Column[Any]:
    return sa.Column("row_version", sa.Integer(), nullable=False, server_default=sa.text("1"))


def _obj_ck(table: str, name: str, column: str) -> sa.CheckConstraint:
    return _ck(table, name, f"jsonb_typeof({column}) = 'object'")


_HOST_REGEX = r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$"

_FUNCTIONS_SQL = (
    """
CREATE FUNCTION swm_prevent_tenant_code_change() RETURNS trigger AS $$
BEGIN
  IF NEW.tenant_code IS DISTINCT FROM OLD.tenant_code THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'tenants: tenant_code is immutable';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql
""",
    """
CREATE FUNCTION swm_prevent_location_cycle() RETURNS trigger AS $$
BEGIN
  IF NEW.parent_id IS NOT NULL THEN
    IF NEW.parent_id = NEW.location_id THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'locations: self parent is forbidden';
    END IF;
    IF EXISTS (
      WITH RECURSIVE anc(location_id, parent_id) AS (
        SELECT l.location_id, l.parent_id FROM locations l WHERE l.location_id = NEW.parent_id
        UNION
        SELECT l.location_id, l.parent_id FROM locations l JOIN anc a ON l.location_id = a.parent_id
      )
      SELECT 1 FROM anc WHERE anc.location_id = NEW.location_id
    ) THEN
      RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'locations: parent cycle is forbidden';
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql
""",
    f"""
CREATE FUNCTION swm_validate_ap_allowed_grant_hosts() RETURNS trigger AS $$
DECLARE
  elem jsonb;
BEGIN
  IF jsonb_typeof(NEW.allowed_grant_hosts_json) <> 'array' THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'allowed_grant_hosts_json must be an array';
  END IF;
  FOR elem IN SELECT value FROM jsonb_array_elements(NEW.allowed_grant_hosts_json) LOOP
    IF jsonb_typeof(elem) <> 'string' OR (elem #>> '{{}}') !~ '{_HOST_REGEX}' THEN
      RAISE EXCEPTION USING ERRCODE = '23514',
        MESSAGE = 'allowed_grant_hosts_json accepts only bare lowercase hostnames (https only)';
    END IF;
  END LOOP;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql
""",
    """
CREATE FUNCTION swm_enforce_campaign_revision_immutability() RETURNS trigger AS $$
BEGIN
  IF OLD.status = 'SUPERSEDED' THEN
    IF NEW IS DISTINCT FROM OLD THEN
      RAISE EXCEPTION USING ERRCODE = '23514',
        MESSAGE = 'campaign_revisions: SUPERSEDED revision is immutable';
    END IF;
  ELSIF OLD.status = 'PUBLISHED' THEN
    IF NEW.status NOT IN ('PUBLISHED', 'SUPERSEDED')
       OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
       OR NEW.campaign_id IS DISTINCT FROM OLD.campaign_id
       OR NEW.revision_no IS DISTINCT FROM OLD.revision_no
       OR NEW.portal_flow_config IS DISTINCT FROM OLD.portal_flow_config
       OR NEW.policy_config IS DISTINCT FROM OLD.policy_config
       OR NEW.schedule_config IS DISTINCT FROM OLD.schedule_config
       OR NEW.target_scope_json IS DISTINCT FROM OLD.target_scope_json
       OR NEW.priority IS DISTINCT FROM OLD.priority
       OR NEW.activated_at IS DISTINCT FROM OLD.activated_at THEN
      RAISE EXCEPTION USING ERRCODE = '23514',
        MESSAGE = 'campaign_revisions: PUBLISHED revision is immutable';
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql
""",
    """
CREATE FUNCTION swm_enforce_portal_attempt_transition() RETURNS trigger AS $$
BEGIN
  IF NEW.status IS DISTINCT FROM OLD.status THEN
    IF NOT (
      (OLD.status = 'INIT' AND NEW.status IN ('RENDERED', 'EXPIRED', 'ERROR'))
      OR (OLD.status = 'RENDERED'
          AND NEW.status IN ('CONSENTED', 'DECLINED', 'EXPIRED', 'ERROR'))
      OR (OLD.status = 'CONSENTED' AND NEW.status IN ('GRANT_INITIATED', 'ERROR'))
    ) THEN
      RAISE EXCEPTION USING ERRCODE = '23514',
        MESSAGE = 'portal_attempts: invalid status transition';
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql
""",
    """
CREATE FUNCTION swm_enforce_network_session_transition() RETURNS trigger AS $$
BEGIN
  IF NEW.lifecycle_state IS DISTINCT FROM OLD.lifecycle_state THEN
    IF NOT (
      (OLD.lifecycle_state = 'PENDING' AND NEW.lifecycle_state IN ('ACTIVE', 'FAILED'))
      OR (OLD.lifecycle_state = 'ACTIVE' AND NEW.lifecycle_state = 'ENDED')
    ) THEN
      RAISE EXCEPTION USING ERRCODE = '23514',
        MESSAGE = 'network_sessions: invalid lifecycle_state transition';
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql
""",
    """
CREATE FUNCTION swm_prevent_audit_logs_mutation() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'audit_logs is append-only';
END;
$$ LANGUAGE plpgsql
""",
)

_TRIGGER_EVENTS = {
    "trg_tenants_immutable_code": "BEFORE UPDATE OF tenant_code",
    "trg_locations_prevent_cycle": "BEFORE INSERT OR UPDATE OF parent_id, tenant_id",
    "trg_access_points_validate_hosts": "BEFORE INSERT OR UPDATE OF allowed_grant_hosts_json",
    "trg_campaign_revisions_immutable": "BEFORE UPDATE",
    "trg_portal_attempts_transition": "BEFORE UPDATE OF status",
    "trg_network_sessions_transition": "BEFORE UPDATE OF lifecycle_state",
    "trg_audit_logs_append_only": "BEFORE UPDATE OR DELETE",
}


def _create_tables() -> None:
    op.create_table(
        "tenants",
        _uuid_col("tenant_id", pk=True),
        sa.Column("tenant_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="DRAFT"),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Etc/UTC"),
        sa.Column("locale", sa.String(16), nullable=False, server_default="vi-VN"),
        sa.Column("mac_hash_key_ref", sa.String(200), nullable=True),
        _ts("created_at", default_now=True),
        _ts("updated_at", default_now=True),
        _row_version(),
        _pk("tenants", "tenant_id"),
        _uq("tenants", "uq_tenants_tenant_code", "tenant_code"),
        _ck("tenants", "tenant_code_not_empty", "length(tenant_code) > 0"),
        _ck("tenants", "status_valid", _in("status", "DRAFT", "ACTIVE", "SUSPENDED", "ARCHIVED")),
        _ck("tenants", "row_version_positive", "row_version >= 1"),
    )

    op.create_table(
        "locations",
        _uuid_col("location_id", pk=True),
        _uuid_col("tenant_id"),
        _uuid_col("parent_id", nullable=True),
        sa.Column("location_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("type", sa.String(16), nullable=False, server_default="SITE"),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("city_code", sa.String(32), nullable=True),
        sa.Column("region_code", sa.String(32), nullable=True),
        sa.Column("geo_lat", sa.Numeric(9, 6), nullable=True),
        sa.Column("geo_lng", sa.Numeric(9, 6), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        _ts("created_at", default_now=True),
        _ts("updated_at", default_now=True),
        _row_version(),
        _pk("locations", "location_id"),
        _fk("locations", ["tenant_id"], "tenants", ["tenant_id"]),
        _fk("locations", ["tenant_id", "parent_id"], "locations", ["tenant_id", "location_id"]),
        _uq("locations", "uq_locations_tenant_code", "tenant_id", "location_code"),
        _uq("locations", "uq_locations_tenant_location", "tenant_id", "location_id"),
        _ck("locations", "type_valid", _in("type", "SITE", "BUILDING", "FLOOR", "ZONE")),
        _ck("locations", "status_valid", _in("status", "ACTIVE", "INACTIVE", "ARCHIVED")),
        _ck("locations", "geo_lat_range", "geo_lat IS NULL OR geo_lat BETWEEN -90 AND 90"),
        _ck("locations", "geo_lng_range", "geo_lng IS NULL OR geo_lng BETWEEN -180 AND 180"),
        _ck("locations", "no_self_parent", "parent_id IS NULL OR parent_id <> location_id"),
        _ck("locations", "row_version_positive", "row_version >= 1"),
    )

    op.create_table(
        "access_points",
        _uuid_col("ap_id", pk=True),
        _uuid_col("tenant_id"),
        _uuid_col("location_id"),
        sa.Column("vendor_code", sa.String(64), nullable=False),
        sa.Column("model_code", sa.String(64), nullable=True),
        sa.Column("ap_identifier", sa.String(128), nullable=False),
        sa.Column("ap_mac_hash", sa.String(160), nullable=True),
        _jsonb("ssid_map"),
        _jsonb("capability_profile_json"),
        _jsonb("allowed_grant_hosts_json", sa.text("'[]'::jsonb")),
        sa.Column("adapter_version", sa.String(32), nullable=True),
        sa.Column("health_state", sa.String(16), nullable=False, server_default="UNKNOWN"),
        _ts("last_observed_at", nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        _ts("created_at", default_now=True),
        _ts("updated_at", default_now=True),
        _row_version(),
        _pk("access_points", "ap_id"),
        _fk("access_points", ["tenant_id"], "tenants", ["tenant_id"]),
        _fk(
            "access_points", ["tenant_id", "location_id"], "locations", ["tenant_id", "location_id"]
        ),
        _uq(
            "access_points",
            "uq_access_points_vendor_identifier",
            "tenant_id",
            "vendor_code",
            "ap_identifier",
        ),
        _uq("access_points", "uq_access_points_tenant_ap", "tenant_id", "ap_id"),
        _ck(
            "access_points",
            "health_state_valid",
            _in("health_state", "HEALTHY", "DEGRADED", "OFFLINE", "UNKNOWN"),
        ),
        _ck(
            "access_points",
            "status_valid",
            _in("status", "ACTIVE", "INACTIVE", "MAINTENANCE", "RETIRED"),
        ),
        _obj_ck("access_points", "ssid_map_object", "ssid_map"),
        _obj_ck("access_points", "capability_profile_object", "capability_profile_json"),
        _ck(
            "access_points",
            "allowed_grant_hosts_array",
            "jsonb_typeof(allowed_grant_hosts_json) = 'array'",
        ),
        _ck("access_points", "row_version_positive", "row_version >= 1"),
    )

    op.create_table(
        "campaigns",
        _uuid_col("campaign_id", pk=True),
        _uuid_col("tenant_id"),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(16), nullable=False, server_default="DRAFT"),
        _uuid_col("active_revision_id", nullable=True),
        _jsonb("kpi_target_json"),
        _ts("created_at", default_now=True),
        _ts("updated_at", default_now=True),
        _row_version(),
        _pk("campaigns", "campaign_id"),
        _fk("campaigns", ["tenant_id"], "tenants", ["tenant_id"]),
        _uq("campaigns", "uq_campaigns_tenant_name", "tenant_id", "name"),
        _uq("campaigns", "uq_campaigns_tenant_campaign", "tenant_id", "campaign_id"),
        _ck(
            "campaigns",
            "status_valid",
            _in("status", "DRAFT", "SCHEDULED", "ACTIVE", "PAUSED", "ENDED", "ARCHIVED"),
        ),
        _obj_ck("campaigns", "kpi_target_object", "kpi_target_json"),
        _ck("campaigns", "row_version_positive", "row_version >= 1"),
    )
    op.create_index(
        "uq_campaigns_one_default_per_tenant",
        "campaigns",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("is_default IS TRUE"),
    )

    op.create_table(
        "campaign_revisions",
        _uuid_col("revision_id", pk=True),
        _uuid_col("tenant_id"),
        _uuid_col("campaign_id"),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        _jsonb("portal_flow_config"),
        _jsonb("policy_config"),
        _jsonb("schedule_config"),
        _jsonb("target_scope_json"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default=sa.text("0")),
        _ts("activated_at", nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="DRAFT"),
        _ts("created_at", default_now=True),
        _pk("campaign_revisions", "revision_id"),
        _fk("campaign_revisions", ["tenant_id"], "tenants", ["tenant_id"]),
        _fk(
            "campaign_revisions",
            ["tenant_id", "campaign_id"],
            "campaigns",
            ["tenant_id", "campaign_id"],
        ),
        _uq(
            "campaign_revisions",
            "uq_campaign_revisions_campaign_no",
            "campaign_id",
            "revision_no",
        ),
        _uq(
            "campaign_revisions",
            "uq_campaign_revisions_tenant_rev",
            "tenant_id",
            "revision_id",
        ),
        _uq(
            "campaign_revisions",
            "uq_campaign_revisions_tenant_camp_rev",
            "tenant_id",
            "campaign_id",
            "revision_id",
        ),
        _ck(
            "campaign_revisions",
            "status_valid",
            _in("status", "DRAFT", "PUBLISHED", "SUPERSEDED"),
        ),
        _ck("campaign_revisions", "revision_no_positive", "revision_no >= 1"),
        _ck(
            "campaign_revisions",
            "published_has_activated_at",
            "status <> 'PUBLISHED' OR activated_at IS NOT NULL",
        ),
        _obj_ck("campaign_revisions", "flow_config_object", "portal_flow_config"),
        _obj_ck("campaign_revisions", "policy_config_object", "policy_config"),
        _obj_ck("campaign_revisions", "schedule_config_object", "schedule_config"),
        _obj_ck("campaign_revisions", "target_scope_object", "target_scope_json"),
    )
    op.create_index(
        "ix_campaign_revisions_resolver",
        "campaign_revisions",
        ["tenant_id", "status", sa.text("priority DESC"), sa.text("activated_at DESC")],
    )
    op.create_foreign_key(
        "fk_campaigns_active_revision_id_campaign_revisions",
        "campaigns",
        "campaign_revisions",
        ["tenant_id", "campaign_id", "active_revision_id"],
        ["tenant_id", "campaign_id", "revision_id"],
    )

    op.create_table(
        "portal_attempts",
        _uuid_col("attempt_id", pk=True),
        _uuid_col("tenant_id"),
        _uuid_col("ap_id"),
        _uuid_col("campaign_revision_id"),
        sa.Column("token_hash", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="INIT"),
        sa.Column("client_mac_hash", sa.String(160), nullable=False),
        sa.Column("client_ip_hash", sa.String(160), nullable=True),
        _jsonb("entry_vendor_context_redacted"),
        _ts("expires_at"),
        sa.Column("correlation_id", sa.String(128), nullable=False),
        sa.Column("source_channel", sa.String(16), nullable=False, server_default="wifi"),
        _ts("created_at", default_now=True),
        _ts("consented_at", nullable=True),
        _ts("grant_initiated_at", nullable=True),
        _pk("portal_attempts", "attempt_id"),
        _fk("portal_attempts", ["tenant_id"], "tenants", ["tenant_id"]),
        _fk("portal_attempts", ["tenant_id", "ap_id"], "access_points", ["tenant_id", "ap_id"]),
        _fk(
            "portal_attempts",
            ["tenant_id", "campaign_revision_id"],
            "campaign_revisions",
            ["tenant_id", "revision_id"],
        ),
        _uq("portal_attempts", "uq_portal_attempts_token_hash", "token_hash"),
        _uq("portal_attempts", "uq_portal_attempts_tenant_attempt", "tenant_id", "attempt_id"),
        _ck(
            "portal_attempts",
            "status_valid",
            _in(
                "status",
                "INIT",
                "RENDERED",
                "CONSENTED",
                "DECLINED",
                "GRANT_INITIATED",
                "EXPIRED",
                "ERROR",
            ),
        ),
        _ck(
            "portal_attempts",
            "source_channel_valid",
            _in("source_channel", "wifi", "email", "sms", "zalo", "other"),
        ),
        _ck("portal_attempts", "expires_after_created", "expires_at > created_at"),
        _ck(
            "portal_attempts",
            "consented_at_state",
            "consented_at IS NULL OR status IN ('CONSENTED', 'GRANT_INITIATED', 'ERROR')",
        ),
        _ck(
            "portal_attempts",
            "grant_initiated_at_state",
            "grant_initiated_at IS NULL OR status = 'GRANT_INITIATED'",
        ),
        _ck(
            "portal_attempts",
            "consented_requires_ts",
            "status <> 'CONSENTED' OR consented_at IS NOT NULL",
        ),
        _ck(
            "portal_attempts",
            "grant_initiated_requires_ts",
            "status <> 'GRANT_INITIATED' "
            "OR (consented_at IS NOT NULL AND grant_initiated_at IS NOT NULL)",
        ),
        _obj_ck("portal_attempts", "vendor_context_object", "entry_vendor_context_redacted"),
    )
    op.create_index(
        "ix_portal_attempts_status_expires_at", "portal_attempts", ["status", "expires_at"]
    )
    op.create_index(
        "ix_portal_attempts_device_visits",
        "portal_attempts",
        ["tenant_id", "client_mac_hash", "created_at"],
    )
    op.create_index("ix_portal_attempts_correlation_id", "portal_attempts", ["correlation_id"])

    op.create_table(
        "network_sessions",
        _uuid_col("session_id", pk=True),
        _uuid_col("tenant_id"),
        _uuid_col("attempt_id"),
        _uuid_col("ap_id"),
        sa.Column("external_session_id", sa.String(128), nullable=True),
        sa.Column("lifecycle_state", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("observation_state", sa.String(16), nullable=False, server_default="UNKNOWN"),
        _ts("started_at", nullable=True),
        _ts("ended_at", nullable=True),
        _ts("last_observed_at", nullable=True),
        sa.Column("end_reason", sa.String(64), nullable=True),
        sa.Column("bytes_in", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("bytes_out", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        _jsonb("location_snapshot"),
        _ts("created_at", default_now=True),
        _ts("updated_at", default_now=True),
        _row_version(),
        _pk("network_sessions", "session_id"),
        _fk("network_sessions", ["tenant_id"], "tenants", ["tenant_id"]),
        _fk(
            "network_sessions",
            ["tenant_id", "attempt_id"],
            "portal_attempts",
            ["tenant_id", "attempt_id"],
        ),
        _fk("network_sessions", ["tenant_id", "ap_id"], "access_points", ["tenant_id", "ap_id"]),
        _uq("network_sessions", "uq_network_sessions_attempt_id", "attempt_id"),
        _uq("network_sessions", "uq_network_sessions_tenant_session", "tenant_id", "session_id"),
        _ck(
            "network_sessions",
            "lifecycle_state_valid",
            _in("lifecycle_state", "PENDING", "ACTIVE", "ENDED", "FAILED"),
        ),
        _ck(
            "network_sessions",
            "observation_state_valid",
            _in("observation_state", "FRESH", "STALE", "UNKNOWN"),
        ),
        _ck(
            "network_sessions",
            "pending_has_no_timestamps",
            "lifecycle_state <> 'PENDING' OR (started_at IS NULL AND ended_at IS NULL)",
        ),
        _ck(
            "network_sessions",
            "active_has_started_only",
            "lifecycle_state <> 'ACTIVE' OR (started_at IS NOT NULL AND ended_at IS NULL)",
        ),
        _ck(
            "network_sessions",
            "ended_has_valid_range",
            "lifecycle_state <> 'ENDED' "
            "OR (started_at IS NOT NULL AND ended_at IS NOT NULL AND ended_at >= started_at)",
        ),
        _ck(
            "network_sessions",
            "failed_never_started",
            "lifecycle_state <> 'FAILED' OR started_at IS NULL",
        ),
        _ck("network_sessions", "bytes_in_non_negative", "bytes_in >= 0"),
        _ck("network_sessions", "bytes_out_non_negative", "bytes_out >= 0"),
        _obj_ck("network_sessions", "location_snapshot_object", "location_snapshot"),
        _ck("network_sessions", "row_version_positive", "row_version >= 1"),
    )
    op.create_index(
        "ix_network_sessions_external_session_id", "network_sessions", ["external_session_id"]
    )

    op.create_table(
        "accounting_events",
        _uuid_col("acct_event_id", pk=True),
        _uuid_col("tenant_id"),
        _uuid_col("session_id", nullable=True),
        sa.Column("source_event_id", sa.String(160), nullable=False),
        sa.Column("type", sa.String(16), nullable=False),
        _ts("occurred_at"),
        _ts("received_at", default_now=True),
        _jsonb("counters"),
        sa.Column("match_status", sa.String(16), nullable=False, server_default="UNMATCHED"),
        _pk("accounting_events", "acct_event_id"),
        _fk("accounting_events", ["tenant_id"], "tenants", ["tenant_id"]),
        _fk(
            "accounting_events",
            ["tenant_id", "session_id"],
            "network_sessions",
            ["tenant_id", "session_id"],
        ),
        _uq(
            "accounting_events",
            "uq_accounting_events_tenant_source",
            "tenant_id",
            "source_event_id",
        ),
        _ck("accounting_events", "type_valid", _in("type", "START", "INTERIM", "STOP")),
        _ck(
            "accounting_events",
            "match_status_valid",
            _in("match_status", "MATCHED", "UNMATCHED", "QUARANTINED"),
        ),
        _ck(
            "accounting_events",
            "matched_requires_session",
            "match_status <> 'MATCHED' OR session_id IS NOT NULL",
        ),
        _obj_ck("accounting_events", "counters_object", "counters"),
    )
    op.create_index(
        "ix_accounting_events_tenant_occurred", "accounting_events", ["tenant_id", "occurred_at"]
    )

    op.create_table(
        "analytics_events",
        _uuid_col("event_id", pk=True),
        _uuid_col("tenant_id"),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("source_event_id", sa.String(160), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("source_channel", sa.String(16), nullable=False, server_default="wifi"),
        _ts("occurred_at"),
        _ts("received_at", default_now=True),
        _uuid_col("attempt_id", nullable=True),
        _uuid_col("session_id", nullable=True),
        _uuid_col("lead_id", nullable=True),
        _uuid_col("campaign_revision_id", nullable=True),
        _uuid_col("location_id", nullable=True),
        _uuid_col("ap_id", nullable=True),
        _jsonb("payload"),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACCEPTED"),
        _pk("analytics_events", "event_id"),
        _fk("analytics_events", ["tenant_id"], "tenants", ["tenant_id"]),
        _fk(
            "analytics_events",
            ["tenant_id", "attempt_id"],
            "portal_attempts",
            ["tenant_id", "attempt_id"],
        ),
        _fk(
            "analytics_events",
            ["tenant_id", "session_id"],
            "network_sessions",
            ["tenant_id", "session_id"],
        ),
        _fk(
            "analytics_events",
            ["tenant_id", "campaign_revision_id"],
            "campaign_revisions",
            ["tenant_id", "revision_id"],
        ),
        _fk(
            "analytics_events",
            ["tenant_id", "location_id"],
            "locations",
            ["tenant_id", "location_id"],
        ),
        _fk(
            "analytics_events",
            ["tenant_id", "ap_id"],
            "access_points",
            ["tenant_id", "ap_id"],
        ),
        _uq(
            "analytics_events",
            "uq_analytics_events_tenant_source",
            "tenant_id",
            "source",
            "source_event_id",
        ),
        _ck(
            "analytics_events",
            "source_valid",
            _in("source", "CLIENT", "SERVER", "ADAPTER", "AAA", "EXTERNAL"),
        ),
        _ck(
            "analytics_events",
            "event_type_valid",
            _in(
                "event_type",
                "PORTAL_STARTED",
                "IMPRESSION",
                "CLICK",
                "FORM_SUBMITTED",
                "CONSENT_ACCEPTED",
                "CONSENT_DECLINED",
                "GRANT_INITIATED",
                "SESSION_ACTIVE",
                "SESSION_ENDED",
                "LEAD_CAPTURED",
                "EXPIRED",
                "ERROR",
            ),
        ),
        _ck(
            "analytics_events",
            "source_channel_valid",
            _in("source_channel", "wifi", "email", "sms", "zalo", "other"),
        ),
        _ck("analytics_events", "status_valid", _in("status", "ACCEPTED", "QUARANTINED")),
        _obj_ck("analytics_events", "payload_object", "payload"),
    )
    op.create_index(
        "ix_analytics_events_tenant_type_occurred",
        "analytics_events",
        ["tenant_id", "event_type", "occurred_at"],
    )
    op.create_index(
        "ix_analytics_events_tenant_rev_occurred",
        "analytics_events",
        ["tenant_id", "campaign_revision_id", "occurred_at"],
    )

    op.create_table(
        "audit_logs",
        _uuid_col("audit_id", pk=True),
        _uuid_col("tenant_id", nullable=True),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("action", sa.String(128), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(128), nullable=True),
        sa.Column("outcome", sa.String(16), nullable=False),
        _jsonb("detail"),
        sa.Column("correlation_id", sa.String(128), nullable=True),
        _ts("occurred_at", default_now=True),
        _pk("audit_logs", "audit_id"),
        _fk("audit_logs", ["tenant_id"], "tenants", ["tenant_id"]),
        _ck("audit_logs", "outcome_valid", _in("outcome", "SUCCESS", "DENIED", "FAILED")),
        _obj_ck("audit_logs", "detail_object", "detail"),
    )
    op.create_index("ix_audit_logs_tenant_occurred", "audit_logs", ["tenant_id", "occurred_at"])
    op.create_index("ix_audit_logs_correlation_id", "audit_logs", ["correlation_id"])


def upgrade() -> None:
    _create_tables()
    for function_sql in _FUNCTIONS_SQL:
        op.execute(_ddl(function_sql))
    for trigger_name, table, function_name in _TRIGGERS:
        op.execute(
            _ddl(
                f"CREATE TRIGGER {trigger_name} {_TRIGGER_EVENTS[trigger_name]} ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION {function_name}()"
            )
        )
    for statement in seed_sql_statements():
        op.execute(_ddl(statement))
    op.execute(
        _ddl(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'swm_radius_reader') THEN "
            "GRANT USAGE ON SCHEMA public TO swm_radius_reader; "
            "GRANT SELECT ON TABLE portal_attempts, network_sessions, campaign_revisions "
            "TO swm_radius_reader; "
            "END IF; END $$"
        )
    )


def downgrade() -> None:
    for trigger_name, table, function_name in reversed(_TRIGGERS):
        op.execute(_ddl(f"DROP TRIGGER IF EXISTS {trigger_name} ON {table}"))
        op.execute(_ddl(f"DROP FUNCTION IF EXISTS {function_name}()"))
    op.drop_constraint(
        "fk_campaigns_active_revision_id_campaign_revisions", "campaigns", type_="foreignkey"
    )
    for table in reversed(_TABLES):
        op.drop_table(table)
