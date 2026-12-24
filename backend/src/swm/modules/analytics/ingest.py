"""Analytics EventIngest service: deduplication, PII guard, snapshot, and UTC (INV-4, 05 §5.1)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from swm.core.errors import ValidationError
from swm.core.time import ensure_utc, utc_now
from swm.db.enums import AnalyticsEventSource, AnalyticsEventStatus
from swm.modules.analytics.pii import sanitize_json_payload, scan_payload_for_pii
from swm.modules.analytics.repository import (
    AnalyticsEventRepository,
    SqlAlchemyAnalyticsEventRepository,
)
from swm.modules.analytics.schemas import (
    AnalyticsEventRecord,
    EventInput,
    EventRecordResult,
    PiiHandlingMode,
)

_logger = logging.getLogger("swm.modules.analytics.ingest")


class PiiPolicyViolationError(ValidationError):
    """Raised in REJECT mode when an analytics payload contains raw PII or secrets (INV-4)."""

    def __init__(self, *, categories: tuple[str, ...]) -> None:
        self.categories = categories
        joined = ", ".join(categories) if categories else "sensitive_data"
        super().__init__(f"Analytics event payload rejected by PII policy ({joined}).")


class EventIngest:
    """Ingest non-PII analytics events with dedupe on (tenant_id, source, source_event_id)."""

    def __init__(
        self,
        repository: AnalyticsEventRepository,
        *,
        pii_mode: PiiHandlingMode = PiiHandlingMode.QUARANTINE,
        max_future_skew_seconds: int = 300,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        if max_future_skew_seconds < 0:
            raise ValueError("max_future_skew_seconds must be non-negative.")
        self._repository = repository
        self._pii_mode = pii_mode
        self._max_future_skew_seconds = max_future_skew_seconds
        self._clock = clock

    @classmethod
    def from_session(
        cls,
        session: AsyncSession,
        *,
        pii_mode: PiiHandlingMode = PiiHandlingMode.QUARANTINE,
        max_future_skew_seconds: int = 300,
        clock: Callable[[], datetime] = utc_now,
    ) -> EventIngest:
        """Construct EventIngest backed by a SQLAlchemy AsyncSession."""
        return cls(
            SqlAlchemyAnalyticsEventRepository(session),
            pii_mode=pii_mode,
            max_future_skew_seconds=max_future_skew_seconds,
            clock=clock,
        )

    async def record(
        self,
        event: EventInput,
        *,
        pii_mode: PiiHandlingMode | None = None,
    ) -> EventRecordResult:
        """Validate, scan for PII, capture snapshot & UTC timestamps, and dedupe-persist."""
        received_at = ensure_utc(self._clock())
        occurred_at = (
            ensure_utc(event.occurred_at) if event.occurred_at is not None else received_at
        )

        mode = pii_mode or self._pii_mode
        scan = scan_payload_for_pii(
            event.payload,
            forbid_form_keys=(event.source == AnalyticsEventSource.CLIENT),
        )
        future_skew_violation = (
            occurred_at - received_at
        ).total_seconds() > self._max_future_skew_seconds

        quarantine_reasons: tuple[str, ...] = ()
        if scan.has_violations:
            _logger.warning(
                "Analytics payload violated PII/secret policy",
                extra={
                    "tenant_id": str(event.tenant_id),
                    "source": event.source.value,
                    "source_event_id": event.source_event_id,
                    "event_type": event.event_type.value,
                    "violation_categories": list(scan.categories),
                    "violation_count": len(scan.findings),
                    "action": mode.value,
                },
            )
            if mode == PiiHandlingMode.REJECT:
                raise PiiPolicyViolationError(categories=scan.categories)

            status = AnalyticsEventStatus.QUARANTINED
            quarantine_reasons = scan.categories
            stored_payload: dict[str, Any] = {
                "quarantine_reason": "pii_detected",
                "violation_categories": list(scan.categories),
                "violation_paths": sorted({finding.path for finding in scan.findings}),
                "violation_count": len(scan.findings),
            }
        elif future_skew_violation:
            _logger.warning(
                "Analytics event quarantined due to future timestamp skew",
                extra={
                    "tenant_id": str(event.tenant_id),
                    "source": event.source.value,
                    "source_event_id": event.source_event_id,
                    "event_type": event.event_type.value,
                },
            )
            status = AnalyticsEventStatus.QUARANTINED
            quarantine_reasons = ("timestamp_future_skew",)
            stored_payload = {
                "quarantine_reason": "timestamp_future_skew",
                "violation_categories": ["timestamp_future_skew"],
            }
        else:
            status = AnalyticsEventStatus.ACCEPTED
            stored_payload = sanitize_json_payload(event.payload)

        candidate = AnalyticsEventRecord(
            event_id=uuid.uuid4(),
            tenant_id=event.tenant_id,
            source=event.source,
            source_event_id=event.source_event_id,
            event_type=event.event_type,
            source_channel=event.source_channel,
            occurred_at=occurred_at,
            received_at=received_at,
            attempt_id=event.attempt_id,
            session_id=event.session_id,
            lead_id=event.lead_id,
            campaign_revision_id=event.campaign_revision_id,
            location_id=event.location_id,
            ap_id=event.ap_id,
            payload=stored_payload,
            status=status,
        )

        stored, inserted = await self._repository.insert_if_absent(candidate)
        effective_reasons: tuple[str, ...] = quarantine_reasons
        if not inserted and stored.status == AnalyticsEventStatus.QUARANTINED:
            raw_cats = stored.payload.get("violation_categories")
            if isinstance(raw_cats, list):
                effective_reasons = tuple(str(cat) for cat in raw_cats)
            elif not effective_reasons:
                reason = stored.payload.get("quarantine_reason")
                if isinstance(reason, str) and reason:
                    effective_reasons = (reason,)
        return EventRecordResult(
            event=stored,
            deduplicated=not inserted,
            quarantined=(stored.status == AnalyticsEventStatus.QUARANTINED),
            quarantine_reasons=effective_reasons,
        )
