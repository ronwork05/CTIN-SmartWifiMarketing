"""Pydantic DTOs for analytics event ingestion and masked append-only audit logs."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from swm.core.time import ensure_utc, parse_iso_utc
from swm.db.enums import (
    AnalyticsEventSource,
    AnalyticsEventStatus,
    AnalyticsEventType,
    AuditOutcome,
    SourceChannel,
)


def _strip_required_str(value: str, field_name: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must not be blank.")
    return stripped


def _parse_optional_utc(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        return parse_iso_utc(value)
    return ensure_utc(value)


def _parse_required_utc(value: datetime | str) -> datetime:
    if isinstance(value, str):
        return parse_iso_utc(value)
    return ensure_utc(value)


def _copy_mapping_object(value: Any, field_name: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field_name} must be a JSON object mapping.")
    return {str(k): deepcopy(v) for k, v in value.items()}


class PiiHandlingMode(StrEnum):
    """Policy for handling analytics payloads containing PII or secrets."""

    QUARANTINE = "QUARANTINE"
    REJECT = "REJECT"


class EventSnapshot(BaseModel):
    """Immutable context snapshot captured at event occurrence time (05 §5.1)."""

    model_config = ConfigDict(frozen=True)

    location_id: UUID | None = None
    campaign_revision_id: UUID | None = None
    ap_id: UUID | None = None


class EventInput(BaseModel):
    """Input DTO for EventIngest.record()."""

    model_config = ConfigDict(frozen=True)

    tenant_id: UUID
    source: AnalyticsEventSource
    source_event_id: str = Field(..., min_length=1, max_length=160)
    event_type: AnalyticsEventType
    source_channel: SourceChannel = SourceChannel.WIFI
    occurred_at: datetime | None = None
    attempt_id: UUID | None = None
    session_id: UUID | None = None
    lead_id: UUID | None = None
    campaign_revision_id: UUID | None = None
    location_id: UUID | None = None
    ap_id: UUID | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("source_event_id")
    @classmethod
    def _validate_source_event_id(cls, value: str) -> str:
        return _strip_required_str(value, "source_event_id")

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _validate_occurred_at(cls, value: datetime | str | None) -> datetime | None:
        return _parse_optional_utc(value)

    @field_validator("payload", mode="before")
    @classmethod
    def _validate_payload(cls, value: Any) -> dict[str, Any]:
        if value is None:
            return {}
        return _copy_mapping_object(value, "payload")


class AnalyticsEventRecord(BaseModel):
    """Persisted representation matching the 16 columns of ``analytics_events``."""

    model_config = ConfigDict(frozen=True)

    event_id: UUID
    tenant_id: UUID
    source: AnalyticsEventSource
    source_event_id: str = Field(..., min_length=1, max_length=160)
    event_type: AnalyticsEventType
    source_channel: SourceChannel
    occurred_at: datetime
    received_at: datetime
    attempt_id: UUID | None = None
    session_id: UUID | None = None
    lead_id: UUID | None = None
    campaign_revision_id: UUID | None = None
    location_id: UUID | None = None
    ap_id: UUID | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    status: AnalyticsEventStatus

    @field_validator("occurred_at", "received_at", mode="before")
    @classmethod
    def _validate_utc_timestamps(cls, value: datetime | str) -> datetime:
        return _parse_required_utc(value)

    @property
    def snapshot(self) -> EventSnapshot:
        """Return context snapshot preserved on this analytics event."""
        return EventSnapshot(
            location_id=self.location_id,
            campaign_revision_id=self.campaign_revision_id,
            ap_id=self.ap_id,
        )


class EventRecordResult(BaseModel):
    """Outcome returned by EventIngest.record()."""

    model_config = ConfigDict(frozen=True)

    event: AnalyticsEventRecord
    deduplicated: bool
    quarantined: bool
    quarantine_reasons: tuple[str, ...] = ()


class AuditLogInput(BaseModel):
    """Input DTO for AuditLogger.record()."""

    model_config = ConfigDict(frozen=True)

    tenant_id: UUID | None = None
    actor_id: str = Field(..., min_length=1, max_length=128)
    action: str = Field(..., min_length=1, max_length=128)
    resource_type: str = Field(..., min_length=1, max_length=64)
    resource_id: str | None = Field(default=None, max_length=128)
    outcome: AuditOutcome
    detail: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str | None = Field(default=None, max_length=128)
    occurred_at: datetime | None = None

    @field_validator("actor_id")
    @classmethod
    def _validate_actor_id(cls, value: str) -> str:
        return _strip_required_str(value, "actor_id")

    @field_validator("action")
    @classmethod
    def _validate_action(cls, value: str) -> str:
        return _strip_required_str(value, "action")

    @field_validator("resource_type")
    @classmethod
    def _validate_resource_type(cls, value: str) -> str:
        return _strip_required_str(value, "resource_type")

    @field_validator("resource_id", "correlation_id")
    @classmethod
    def _validate_optional_stripped_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _validate_occurred_at(cls, value: datetime | str | None) -> datetime | None:
        return _parse_optional_utc(value)

    @field_validator("detail", mode="before")
    @classmethod
    def _validate_detail(cls, value: Any) -> dict[str, Any]:
        if value is None:
            return {}
        return _copy_mapping_object(value, "detail")


class AuditLogRecord(BaseModel):
    """Persisted representation matching the 10 columns of ``audit_logs``."""

    model_config = ConfigDict(frozen=True)

    audit_id: UUID
    tenant_id: UUID | None = None
    actor_id: str = Field(..., min_length=1, max_length=128)
    action: str = Field(..., min_length=1, max_length=128)
    resource_type: str = Field(..., min_length=1, max_length=64)
    resource_id: str | None = Field(default=None, max_length=128)
    outcome: AuditOutcome
    detail: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str | None = Field(default=None, max_length=128)
    occurred_at: datetime

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _validate_occurred_at(cls, value: datetime | str) -> datetime:
        return _parse_required_utc(value)
