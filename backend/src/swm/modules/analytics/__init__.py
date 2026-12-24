"""Analytics & Audit module: EventIngest (dedupe + PII guard) and masked AuditLogger."""

from __future__ import annotations

from swm.modules.analytics.audit import AuditLogger
from swm.modules.analytics.ingest import EventIngest, PiiPolicyViolationError
from swm.modules.analytics.pii import (
    PiiFinding,
    PiiScanResult,
    mask_audit_detail,
    sanitize_json_payload,
    scan_payload_for_pii,
    scrub_free_text,
)
from swm.modules.analytics.repository import (
    AnalyticsEventRepository,
    AuditLogRepository,
    InMemoryAnalyticsEventRepository,
    InMemoryAuditLogRepository,
    SqlAlchemyAnalyticsEventRepository,
    SqlAlchemyAuditLogRepository,
)
from swm.modules.analytics.schemas import (
    AnalyticsEventRecord,
    AuditLogInput,
    AuditLogRecord,
    EventInput,
    EventRecordResult,
    EventSnapshot,
    PiiHandlingMode,
)

__all__ = [
    "AnalyticsEventRecord",
    "AnalyticsEventRepository",
    "AuditLogInput",
    "AuditLogRecord",
    "AuditLogRepository",
    "AuditLogger",
    "EventIngest",
    "EventInput",
    "EventRecordResult",
    "EventSnapshot",
    "InMemoryAnalyticsEventRepository",
    "InMemoryAuditLogRepository",
    "PiiFinding",
    "PiiHandlingMode",
    "PiiPolicyViolationError",
    "PiiScanResult",
    "SqlAlchemyAnalyticsEventRepository",
    "SqlAlchemyAuditLogRepository",
    "mask_audit_detail",
    "sanitize_json_payload",
    "scan_payload_for_pii",
    "scrub_free_text",
]
