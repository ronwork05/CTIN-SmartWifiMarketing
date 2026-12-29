"""AAA module: RADIUS AccountingIngest, deduplication, and session reconciliation (INV-1)."""

from __future__ import annotations

from swm.modules.aaa.errors import InvalidAccountingEventError, SessionConcurrencyError
from swm.modules.aaa.ingest import (
    AccountingIngest,
    AnalyticsEventEmitter,
    resolve_aaa_tenant_id,
)
from swm.modules.aaa.repository import (
    AaaRepository,
    InMemoryAaaRepository,
    SqlAlchemyAaaRepository,
)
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
    normalize_accounting_event_type,
)

__all__ = [
    "AaaRepository",
    "AccountingEventInput",
    "AccountingEventRecord",
    "AccountingHandleResult",
    "AccountingIngest",
    "AnalyticsEventEmitter",
    "AuthDecisionInput",
    "AuthDecisionResult",
    "AuthDecisionType",
    "InMemoryAaaRepository",
    "InvalidAccountingEventError",
    "NetworkSessionRecord",
    "ObservationSweepResult",
    "ObservationThresholds",
    "SessionConcurrencyError",
    "SessionReconciliationRecord",
    "SqlAlchemyAaaRepository",
    "classify_observation_state",
    "normalize_accounting_event_type",
    "resolve_aaa_tenant_id",
]
