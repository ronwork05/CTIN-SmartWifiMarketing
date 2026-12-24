"""Database layer: SQLAlchemy 2.0 async models, session helpers and CP1 seed."""

from __future__ import annotations

from swm.db.base import NAMING_CONVENTION, Base, UTCDateTime
from swm.db.enums import (
    PORTAL_ATTEMPT_ALLOWED_TRANSITIONS,
    SESSION_LIFECYCLE_ALLOWED_TRANSITIONS,
    PortalAttemptStatus,
    SessionLifecycleState,
    SessionObservationState,
)
from swm.db.models import (
    AccessPoint,
    AccountingEvent,
    AnalyticsEvent,
    AuditLog,
    Campaign,
    CampaignRevision,
    Location,
    NetworkSession,
    PortalAttempt,
    Tenant,
)
from swm.db.seed import (
    SEED_AP22_ID,
    SEED_DEFAULT_CAMPAIGN_ID,
    SEED_DEFAULT_REVISION_ID,
    SEED_LOCATION_ID,
    SEED_TENANT_ID,
    seed_cp1_foundation,
)
from swm.db.session import (
    check_db_connection,
    create_async_engine_from_settings,
    create_async_engine_from_url,
    create_session_factory,
    normalize_async_database_url,
)

__all__ = [
    "NAMING_CONVENTION",
    "PORTAL_ATTEMPT_ALLOWED_TRANSITIONS",
    "SEED_AP22_ID",
    "SEED_DEFAULT_CAMPAIGN_ID",
    "SEED_DEFAULT_REVISION_ID",
    "SEED_LOCATION_ID",
    "SEED_TENANT_ID",
    "SESSION_LIFECYCLE_ALLOWED_TRANSITIONS",
    "AccessPoint",
    "AccountingEvent",
    "AnalyticsEvent",
    "AuditLog",
    "Base",
    "Campaign",
    "CampaignRevision",
    "Location",
    "NetworkSession",
    "PortalAttempt",
    "PortalAttemptStatus",
    "SessionLifecycleState",
    "SessionObservationState",
    "Tenant",
    "UTCDateTime",
    "check_db_connection",
    "create_async_engine_from_settings",
    "create_async_engine_from_url",
    "create_session_factory",
    "normalize_async_database_url",
    "seed_cp1_foundation",
]
