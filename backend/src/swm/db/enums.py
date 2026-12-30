"""Canonical enumerations for the CP1 data model (Planning/05 §2, §5; SDD §2)."""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "PORTAL_ATTEMPT_ALLOWED_TRANSITIONS",
    "SESSION_LIFECYCLE_ALLOWED_TRANSITIONS",
    "AccountingEventType",
    "AccountingMatchStatus",
    "AdminPermission",
    "AnalyticsEventSource",
    "AnalyticsEventStatus",
    "AnalyticsEventType",
    "ApHealthState",
    "ApStatus",
    "AuditOutcome",
    "CampaignRevisionStatus",
    "CampaignStatus",
    "LocationStatus",
    "LocationType",
    "MembershipStatus",
    "PortalAttemptStatus",
    "SessionLifecycleState",
    "SessionObservationState",
    "SourceChannel",
    "SystemRoleName",
    "TenantStatus",
    "UserStatus",
    "enum_values_sql",
]


class TenantStatus(StrEnum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    ARCHIVED = "ARCHIVED"


class LocationType(StrEnum):
    SITE = "SITE"
    BUILDING = "BUILDING"
    FLOOR = "FLOOR"
    ZONE = "ZONE"


class LocationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    ARCHIVED = "ARCHIVED"


class ApHealthState(StrEnum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    OFFLINE = "OFFLINE"
    UNKNOWN = "UNKNOWN"


class ApStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    MAINTENANCE = "MAINTENANCE"
    RETIRED = "RETIRED"


class CampaignStatus(StrEnum):
    DRAFT = "DRAFT"
    SCHEDULED = "SCHEDULED"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ENDED = "ENDED"
    ARCHIVED = "ARCHIVED"


class CampaignRevisionStatus(StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    SUPERSEDED = "SUPERSEDED"


class PortalAttemptStatus(StrEnum):
    INIT = "INIT"
    RENDERED = "RENDERED"
    CONSENTED = "CONSENTED"
    DECLINED = "DECLINED"
    GRANT_INITIATED = "GRANT_INITIATED"
    EXPIRED = "EXPIRED"
    ERROR = "ERROR"


class SessionLifecycleState(StrEnum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"
    FAILED = "FAILED"


class SessionObservationState(StrEnum):
    FRESH = "FRESH"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class AccountingEventType(StrEnum):
    START = "START"
    INTERIM = "INTERIM"
    STOP = "STOP"


class AccountingMatchStatus(StrEnum):
    MATCHED = "MATCHED"
    UNMATCHED = "UNMATCHED"
    QUARANTINED = "QUARANTINED"


class AnalyticsEventSource(StrEnum):
    CLIENT = "CLIENT"
    SERVER = "SERVER"
    ADAPTER = "ADAPTER"
    AAA = "AAA"
    EXTERNAL = "EXTERNAL"


class AnalyticsEventType(StrEnum):
    PORTAL_STARTED = "PORTAL_STARTED"
    IMPRESSION = "IMPRESSION"
    CLICK = "CLICK"
    FORM_SUBMITTED = "FORM_SUBMITTED"
    CONSENT_ACCEPTED = "CONSENT_ACCEPTED"
    CONSENT_DECLINED = "CONSENT_DECLINED"
    GRANT_INITIATED = "GRANT_INITIATED"
    SESSION_ACTIVE = "SESSION_ACTIVE"
    SESSION_ENDED = "SESSION_ENDED"
    LEAD_CAPTURED = "LEAD_CAPTURED"
    EXPIRED = "EXPIRED"
    ERROR = "ERROR"


class SourceChannel(StrEnum):
    WIFI = "wifi"
    EMAIL = "email"
    SMS = "sms"
    ZALO = "zalo"
    OTHER = "other"


class AnalyticsEventStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    QUARANTINED = "QUARANTINED"


class AuditOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    DENIED = "DENIED"
    FAILED = "FAILED"


class UserStatus(StrEnum):
    ACTIVE = "ACTIVE"
    LOCKED = "LOCKED"
    DISABLED = "DISABLED"


class MembershipStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    REVOKED = "REVOKED"


class AdminPermission(StrEnum):
    NMS_VIEW = "nms.view"
    NMS_MANAGE = "nms.manage"
    CAMPAIGN_MANAGE = "campaign.manage"
    AUDIT_VIEW = "audit.view"


class SystemRoleName(StrEnum):
    TENANT_ADMIN = "tenant_admin"
    NMS_OPERATOR = "nms_operator"


_P = PortalAttemptStatus

# SDD §2.1 state machine for portal_attempts.status.
PORTAL_ATTEMPT_ALLOWED_TRANSITIONS: dict[PortalAttemptStatus, frozenset[PortalAttemptStatus]] = {
    _P.INIT: frozenset({_P.RENDERED, _P.EXPIRED, _P.ERROR}),
    _P.RENDERED: frozenset({_P.CONSENTED, _P.DECLINED, _P.EXPIRED, _P.ERROR}),
    _P.CONSENTED: frozenset({_P.GRANT_INITIATED, _P.ERROR}),
    _P.DECLINED: frozenset(),
    _P.GRANT_INITIATED: frozenset(),
    _P.EXPIRED: frozenset(),
    _P.ERROR: frozenset(),
}

_S = SessionLifecycleState

# SDD §2.2 state machine for network_sessions.lifecycle_state (ACTIVE->ACTIVE = Interim-Update).
SESSION_LIFECYCLE_ALLOWED_TRANSITIONS: dict[
    SessionLifecycleState, frozenset[SessionLifecycleState]
] = {
    _S.PENDING: frozenset({_S.ACTIVE, _S.FAILED}),
    _S.ACTIVE: frozenset({_S.ACTIVE, _S.ENDED}),
    _S.ENDED: frozenset(),
    _S.FAILED: frozenset(),
}


def enum_values_sql(enum_cls: type[StrEnum]) -> str:
    """Return a SQL fragment like ``'A', 'B'`` for CHECK ... IN (...) clauses."""
    return ", ".join(f"'{member.value}'" for member in enum_cls)
