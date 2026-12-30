"""SQLAlchemy 2.0 ORM models for the 10 CP1 tables (Planning/05 §2, ADR-010).

Legacy PoC table names are intentionally absent. All timestamps are ``timestamptz`` (UTC).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from swm.db.base import Base, UTCDateTime
from swm.db.enums import (
    AccountingEventType,
    AccountingMatchStatus,
    AnalyticsEventSource,
    AnalyticsEventStatus,
    AnalyticsEventType,
    ApHealthState,
    ApStatus,
    AuditOutcome,
    CampaignRevisionStatus,
    CampaignStatus,
    LocationStatus,
    LocationType,
    MembershipStatus,
    PortalAttemptStatus,
    SessionLifecycleState,
    SessionObservationState,
    SourceChannel,
    TenantStatus,
    UserStatus,
    enum_values_sql,
)

__all__ = [
    "AccessPoint",
    "AccountingEvent",
    "AnalyticsEvent",
    "AuditLog",
    "Campaign",
    "CampaignRevision",
    "Location",
    "Membership",
    "NetworkSession",
    "PortalAttempt",
    "Role",
    "Tenant",
    "User",
]

_NOW = text("now()")
_UUID_DEFAULT = text("gen_random_uuid()")
_EMPTY_OBJECT = text("'{}'::jsonb")
_EMPTY_ARRAY = text("'[]'::jsonb")


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=_UUID_DEFAULT
    )


def _created_at() -> Mapped[datetime]:
    return mapped_column(UTCDateTime, nullable=False, server_default=_NOW)


def _updated_at() -> Mapped[datetime]:
    return mapped_column(UTCDateTime, nullable=False, server_default=_NOW, onupdate=func.now())


def _row_version() -> Mapped[int]:
    return mapped_column(Integer, nullable=False, default=1, server_default=text("1"))


def _json_object() -> Mapped[dict[str, Any]]:
    return mapped_column(JSONB, nullable=False, default=dict, server_default=_EMPTY_OBJECT)


def _in(column: str, enum_cls: Any) -> str:
    return f"{column} IN ({enum_values_sql(enum_cls)})"


class Tenant(Base):
    __tablename__ = "tenants"
    __table_args__ = (
        CheckConstraint("length(tenant_code) > 0", name="tenant_code_not_empty"),
        CheckConstraint(_in("status", TenantStatus), name="status_valid"),
        CheckConstraint("row_version >= 1", name="row_version_positive"),
    )

    tenant_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="DRAFT")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default="Etc/UTC")
    locale: Mapped[str] = mapped_column(String(16), nullable=False, server_default="vi-VN")
    mac_hash_key_ref: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    row_version: Mapped[int] = _row_version()


class Location(Base):
    __tablename__ = "locations"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            ["locations.tenant_id", "locations.location_id"],
        ),
        UniqueConstraint("tenant_id", "location_code", name="uq_locations_tenant_code"),
        UniqueConstraint("tenant_id", "location_id", name="uq_locations_tenant_location"),
        CheckConstraint(_in("type", LocationType), name="type_valid"),
        CheckConstraint(_in("status", LocationStatus), name="status_valid"),
        CheckConstraint("geo_lat IS NULL OR geo_lat BETWEEN -90 AND 90", name="geo_lat_range"),
        CheckConstraint("geo_lng IS NULL OR geo_lng BETWEEN -180 AND 180", name="geo_lng_range"),
        CheckConstraint("parent_id IS NULL OR parent_id <> location_id", name="no_self_parent"),
        CheckConstraint("row_version >= 1", name="row_version_positive"),
    )

    location_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    location_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False, server_default="SITE")
    address: Mapped[str | None] = mapped_column(Text)
    city_code: Mapped[str | None] = mapped_column(String(32))
    region_code: Mapped[str | None] = mapped_column(String(32))
    geo_lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    geo_lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    timezone: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    row_version: Mapped[int] = _row_version()


class AccessPoint(Base):
    __tablename__ = "access_points"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        ForeignKeyConstraint(
            ["tenant_id", "location_id"],
            ["locations.tenant_id", "locations.location_id"],
        ),
        UniqueConstraint(
            "tenant_id", "vendor_code", "ap_identifier", name="uq_access_points_vendor_identifier"
        ),
        UniqueConstraint("tenant_id", "ap_id", name="uq_access_points_tenant_ap"),
        CheckConstraint(_in("health_state", ApHealthState), name="health_state_valid"),
        CheckConstraint(_in("status", ApStatus), name="status_valid"),
        CheckConstraint("jsonb_typeof(ssid_map) = 'object'", name="ssid_map_object"),
        CheckConstraint(
            "jsonb_typeof(capability_profile_json) = 'object'", name="capability_profile_object"
        ),
        CheckConstraint(
            "jsonb_typeof(allowed_grant_hosts_json) = 'array'", name="allowed_grant_hosts_array"
        ),
        CheckConstraint("row_version >= 1", name="row_version_positive"),
    )

    ap_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    vendor_code: Mapped[str] = mapped_column(String(64), nullable=False)
    model_code: Mapped[str | None] = mapped_column(String(64))
    ap_identifier: Mapped[str] = mapped_column(String(128), nullable=False)
    ap_mac_hash: Mapped[str | None] = mapped_column(String(160))
    ssid_map: Mapped[dict[str, Any]] = _json_object()
    capability_profile_json: Mapped[dict[str, Any]] = _json_object()
    allowed_grant_hosts_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=_EMPTY_ARRAY
    )
    adapter_version: Mapped[str | None] = mapped_column(String(32))
    health_state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="UNKNOWN")
    last_observed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    row_version: Mapped[int] = _row_version()


class Campaign(Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        ForeignKeyConstraint(
            ["tenant_id", "campaign_id", "active_revision_id"],
            [
                "campaign_revisions.tenant_id",
                "campaign_revisions.campaign_id",
                "campaign_revisions.revision_id",
            ],
            name="fk_campaigns_active_revision_id_campaign_revisions",
            use_alter=True,
        ),
        UniqueConstraint("tenant_id", "name", name="uq_campaigns_tenant_name"),
        UniqueConstraint("tenant_id", "campaign_id", name="uq_campaigns_tenant_campaign"),
        CheckConstraint(_in("status", CampaignStatus), name="status_valid"),
        CheckConstraint("jsonb_typeof(kpi_target_json) = 'object'", name="kpi_target_object"),
        CheckConstraint("row_version >= 1", name="row_version_positive"),
        Index(
            "uq_campaigns_one_default_per_tenant",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_default IS TRUE"),
        ),
    )

    campaign_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="DRAFT")
    active_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    kpi_target_json: Mapped[dict[str, Any]] = _json_object()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    row_version: Mapped[int] = _row_version()


class CampaignRevision(Base):
    __tablename__ = "campaign_revisions"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        ForeignKeyConstraint(
            ["tenant_id", "campaign_id"],
            ["campaigns.tenant_id", "campaigns.campaign_id"],
        ),
        UniqueConstraint("campaign_id", "revision_no", name="uq_campaign_revisions_campaign_no"),
        UniqueConstraint("tenant_id", "revision_id", name="uq_campaign_revisions_tenant_rev"),
        UniqueConstraint(
            "tenant_id", "campaign_id", "revision_id", name="uq_campaign_revisions_tenant_camp_rev"
        ),
        CheckConstraint(_in("status", CampaignRevisionStatus), name="status_valid"),
        CheckConstraint("revision_no >= 1", name="revision_no_positive"),
        CheckConstraint(
            "status <> 'PUBLISHED' OR activated_at IS NOT NULL", name="published_has_activated_at"
        ),
        CheckConstraint("jsonb_typeof(portal_flow_config) = 'object'", name="flow_config_object"),
        CheckConstraint("jsonb_typeof(policy_config) = 'object'", name="policy_config_object"),
        CheckConstraint("jsonb_typeof(schedule_config) = 'object'", name="schedule_config_object"),
        CheckConstraint("jsonb_typeof(target_scope_json) = 'object'", name="target_scope_object"),
        Index(
            "ix_campaign_revisions_resolver",
            "tenant_id",
            "status",
            text("priority DESC"),
            text("activated_at DESC"),
        ),
    )

    revision_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    campaign_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    portal_flow_config: Mapped[dict[str, Any]] = _json_object()
    policy_config: Mapped[dict[str, Any]] = _json_object()
    schedule_config: Mapped[dict[str, Any]] = _json_object()
    target_scope_json: Mapped[dict[str, Any]] = _json_object()
    priority: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    activated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="DRAFT")
    created_at: Mapped[datetime] = _created_at()


class PortalAttempt(Base):
    __tablename__ = "portal_attempts"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        ForeignKeyConstraint(
            ["tenant_id", "ap_id"],
            ["access_points.tenant_id", "access_points.ap_id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "campaign_revision_id"],
            ["campaign_revisions.tenant_id", "campaign_revisions.revision_id"],
        ),
        UniqueConstraint("token_hash", name="uq_portal_attempts_token_hash"),
        UniqueConstraint("tenant_id", "attempt_id", name="uq_portal_attempts_tenant_attempt"),
        CheckConstraint(_in("status", PortalAttemptStatus), name="status_valid"),
        CheckConstraint(_in("source_channel", SourceChannel), name="source_channel_valid"),
        CheckConstraint("expires_at > created_at", name="expires_after_created"),
        CheckConstraint(
            "consented_at IS NULL OR status IN ('CONSENTED', 'GRANT_INITIATED', 'ERROR')",
            name="consented_at_state",
        ),
        CheckConstraint(
            "grant_initiated_at IS NULL OR status = 'GRANT_INITIATED'",
            name="grant_initiated_at_state",
        ),
        CheckConstraint(
            "status <> 'CONSENTED' OR consented_at IS NOT NULL", name="consented_requires_ts"
        ),
        CheckConstraint(
            "status <> 'GRANT_INITIATED' "
            "OR (consented_at IS NOT NULL AND grant_initiated_at IS NOT NULL)",
            name="grant_initiated_requires_ts",
        ),
        CheckConstraint(
            "jsonb_typeof(entry_vendor_context_redacted) = 'object'", name="vendor_context_object"
        ),
        Index("ix_portal_attempts_status_expires_at", "status", "expires_at"),
        Index("ix_portal_attempts_device_visits", "tenant_id", "client_mac_hash", "created_at"),
        Index("ix_portal_attempts_correlation_id", "correlation_id"),
    )

    attempt_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ap_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    campaign_revision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="INIT")
    client_mac_hash: Mapped[str] = mapped_column(String(160), nullable=False)
    client_ip_hash: Mapped[str | None] = mapped_column(String(160))
    entry_vendor_context_redacted: Mapped[dict[str, Any]] = _json_object()
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source_channel: Mapped[str] = mapped_column(String(16), nullable=False, server_default="wifi")
    created_at: Mapped[datetime] = _created_at()
    consented_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    grant_initiated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class NetworkSession(Base):
    __tablename__ = "network_sessions"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        ForeignKeyConstraint(
            ["tenant_id", "attempt_id"],
            ["portal_attempts.tenant_id", "portal_attempts.attempt_id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "ap_id"],
            ["access_points.tenant_id", "access_points.ap_id"],
        ),
        UniqueConstraint("attempt_id", name="uq_network_sessions_attempt_id"),
        UniqueConstraint("tenant_id", "session_id", name="uq_network_sessions_tenant_session"),
        CheckConstraint(
            _in("lifecycle_state", SessionLifecycleState), name="lifecycle_state_valid"
        ),
        CheckConstraint(
            _in("observation_state", SessionObservationState), name="observation_state_valid"
        ),
        CheckConstraint(
            "lifecycle_state <> 'PENDING' OR (started_at IS NULL AND ended_at IS NULL)",
            name="pending_has_no_timestamps",
        ),
        CheckConstraint(
            "lifecycle_state <> 'ACTIVE' OR (started_at IS NOT NULL AND ended_at IS NULL)",
            name="active_has_started_only",
        ),
        CheckConstraint(
            "lifecycle_state <> 'ENDED' "
            "OR (started_at IS NOT NULL AND ended_at IS NOT NULL AND ended_at >= started_at)",
            name="ended_has_valid_range",
        ),
        CheckConstraint(
            "lifecycle_state <> 'FAILED' OR started_at IS NULL", name="failed_never_started"
        ),
        CheckConstraint("bytes_in >= 0", name="bytes_in_non_negative"),
        CheckConstraint("bytes_out >= 0", name="bytes_out_non_negative"),
        CheckConstraint(
            "jsonb_typeof(location_snapshot) = 'object'", name="location_snapshot_object"
        ),
        CheckConstraint("row_version >= 1", name="row_version_positive"),
        Index("ix_network_sessions_external_session_id", "external_session_id"),
    )

    session_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    attempt_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ap_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    external_session_id: Mapped[str | None] = mapped_column(String(128))
    lifecycle_state: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="PENDING"
    )
    observation_state: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="UNKNOWN"
    )
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_observed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    end_reason: Mapped[str | None] = mapped_column(String(64))
    bytes_in: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    bytes_out: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    location_snapshot: Mapped[dict[str, Any]] = _json_object()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    row_version: Mapped[int] = _row_version()


class AccountingEvent(Base):
    __tablename__ = "accounting_events"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        ForeignKeyConstraint(
            ["tenant_id", "session_id"],
            ["network_sessions.tenant_id", "network_sessions.session_id"],
        ),
        UniqueConstraint("tenant_id", "source_event_id", name="uq_accounting_events_tenant_source"),
        CheckConstraint(_in("type", AccountingEventType), name="type_valid"),
        CheckConstraint(_in("match_status", AccountingMatchStatus), name="match_status_valid"),
        CheckConstraint(
            "match_status <> 'MATCHED' OR session_id IS NOT NULL", name="matched_requires_session"
        ),
        CheckConstraint("jsonb_typeof(counters) = 'object'", name="counters_object"),
        Index("ix_accounting_events_tenant_occurred", "tenant_id", "occurred_at"),
    )

    acct_event_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    source_event_id: Mapped[str] = mapped_column(String(160), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    received_at: Mapped[datetime] = _created_at()
    counters: Mapped[dict[str, Any]] = _json_object()
    match_status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="UNMATCHED"
    )


class AnalyticsEvent(Base):
    __tablename__ = "analytics_events"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        ForeignKeyConstraint(
            ["tenant_id", "attempt_id"],
            ["portal_attempts.tenant_id", "portal_attempts.attempt_id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "session_id"],
            ["network_sessions.tenant_id", "network_sessions.session_id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "campaign_revision_id"],
            ["campaign_revisions.tenant_id", "campaign_revisions.revision_id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "location_id"],
            ["locations.tenant_id", "locations.location_id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "ap_id"],
            ["access_points.tenant_id", "access_points.ap_id"],
        ),
        UniqueConstraint(
            "tenant_id", "source", "source_event_id", name="uq_analytics_events_tenant_source"
        ),
        CheckConstraint(_in("source", AnalyticsEventSource), name="source_valid"),
        CheckConstraint(_in("event_type", AnalyticsEventType), name="event_type_valid"),
        CheckConstraint(_in("source_channel", SourceChannel), name="source_channel_valid"),
        CheckConstraint(_in("status", AnalyticsEventStatus), name="status_valid"),
        CheckConstraint("jsonb_typeof(payload) = 'object'", name="payload_object"),
        Index("ix_analytics_events_tenant_type_occurred", "tenant_id", "event_type", "occurred_at"),
        Index(
            "ix_analytics_events_tenant_rev_occurred",
            "tenant_id",
            "campaign_revision_id",
            "occurred_at",
        ),
    )

    event_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    source_event_id: Mapped[str] = mapped_column(String(160), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_channel: Mapped[str] = mapped_column(String(16), nullable=False, server_default="wifi")
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    received_at: Mapped[datetime] = _created_at()
    attempt_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # No FK in CP1: the `leads` table is introduced by m002_cp2_lead_consent.
    lead_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    campaign_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    location_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ap_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payload: Mapped[dict[str, Any]] = _json_object()
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACCEPTED")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        CheckConstraint(_in("outcome", AuditOutcome), name="outcome_valid"),
        CheckConstraint("jsonb_typeof(detail) = 'object'", name="detail_object"),
        Index("ix_audit_logs_tenant_occurred", "tenant_id", "occurred_at"),
        Index("ix_audit_logs_correlation_id", "correlation_id"),
    )

    audit_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(128))
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    detail: Mapped[dict[str, Any]] = _json_object()
    correlation_id: Mapped[str | None] = mapped_column(String(128))
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, server_default=_NOW)


def _default_location_scope() -> dict[str, Any]:
    return {"all": False, "location_ids": []}


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        Index("uq_users_email_lower", text("lower(email)"), unique=True),
        CheckConstraint(
            "length(btrim(email)) > 0 AND email = lower(btrim(email))",
            name="email_normalized",
        ),
        CheckConstraint(_in("status", UserStatus), name="status_valid"),
        CheckConstraint("auth_version >= 1", name="auth_version_positive"),
        CheckConstraint("row_version >= 1", name="row_version_positive"),
    )

    user_id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    auth_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    mfa_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    mfa_secret_enc: Mapped[str | None] = mapped_column(Text)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    row_version: Mapped[int] = _row_version()


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        UniqueConstraint("tenant_id", "name", name="uq_roles_tenant_name"),
        Index(
            "uq_roles_platform_name",
            "name",
            unique=True,
            postgresql_where=text("tenant_id IS NULL"),
        ),
        CheckConstraint("length(btrim(name)) > 0", name="name_not_empty"),
        CheckConstraint("array_position(permissions, NULL) IS NULL", name="permissions_no_nulls"),
        CheckConstraint("row_version >= 1", name="row_version_positive"),
    )

    role_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))
    permissions: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("ARRAY[]::text[]")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    row_version: Mapped[int] = _row_version()


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
        ForeignKeyConstraint(["user_id"], ["users.user_id"]),
        UniqueConstraint("tenant_id", "user_id", name="uq_memberships_tenant_user"),
        CheckConstraint(_in("status", MembershipStatus), name="status_valid"),
        CheckConstraint("cardinality(role_ids) >= 1", name="role_ids_non_empty"),
        CheckConstraint("array_position(role_ids, NULL) IS NULL", name="role_ids_no_nulls"),
        CheckConstraint("jsonb_typeof(location_scope) = 'object'", name="location_scope_object"),
        CheckConstraint("auth_version >= 1", name="auth_version_positive"),
        CheckConstraint("row_version >= 1", name="row_version_positive"),
        Index("ix_memberships_user_id", "user_id"),
        Index("ix_memberships_tenant_status", "tenant_id", "status"),
    )

    membership_id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    role_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), nullable=False)
    location_scope: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=_default_location_scope,
        server_default=text('\'{"all": false, "location_ids": []}\'::jsonb'),
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    auth_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    row_version: Mapped[int] = _row_version()
