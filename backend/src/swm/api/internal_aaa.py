"""Docker-internal AAA ingestion endpoints for FreeRADIUS rlm_rest (CP1-13, INV-1..4)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from swm.api.deps import (
    AppRuntime,
    get_aaa_ingest,
    get_db_session,
    get_runtime,
    lookup_attempt_by_id,
)
from swm.api.errors import resolve_request_correlation_id
from swm.core.errors import ForbiddenError, NotFoundError, UnauthenticatedError, ValidationError
from swm.core.security import constant_time_equals
from swm.core.time import ensure_utc, utc_now
from swm.db.enums import (
    AccountingMatchStatus,
    SessionLifecycleState,
    SessionObservationState,
)
from swm.modules.aaa import (
    AccountingEventInput,
    AccountingIngest,
    AuthDecisionInput,
    AuthDecisionType,
    resolve_aaa_tenant_id,
)

router = APIRouter(prefix="/internal/aaa", tags=["internal-aaa"])


def verify_internal_aaa_token(
    x_internal_aaa_token: str | None = Header(default=None, alias="X-Internal-AAA-Token"),
    runtime: AppRuntime = Depends(get_runtime),  # noqa: B008
) -> None:
    """Enforce Docker-internal shared token auth matching FreeRADIUS rlm_rest config."""
    if x_internal_aaa_token is None or not x_internal_aaa_token.strip():
        raise UnauthenticatedError("Missing internal AAA authentication token.")
    if not constant_time_equals(x_internal_aaa_token.strip(), runtime.internal_aaa_token):
        raise ForbiddenError("Invalid internal AAA authentication token.")


class AccountingIngestResponse(BaseModel):
    """Response schema for ``POST /internal/aaa/accounting``."""

    model_config = ConfigDict(frozen=True)

    acct_event_id: UUID
    match_status: AccountingMatchStatus
    deduplicated: bool
    session_updated: bool
    session_lifecycle_state: SessionLifecycleState | None = None
    session_observation_state: SessionObservationState | None = None
    quarantine_reason: str | None = None
    correlation_id: str


class AuthDecisionRequest(BaseModel):
    """Request schema for ``POST /internal/aaa/auth-decision``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    attempt_id: UUID
    decision: AuthDecisionType
    occurred_at: datetime
    reason: str | None = Field(default=None, max_length=64)

    @field_validator("occurred_at")
    @classmethod
    def _validate_occurred_at_utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class AuthDecisionResponse(BaseModel):
    """Response schema for ``POST /internal/aaa/auth-decision``."""

    model_config = ConfigDict(frozen=True)

    session_updated: bool
    lifecycle_state: SessionLifecycleState | None = None
    correlation_id: str


@router.post(
    "/accounting",
    response_model=AccountingIngestResponse,
    dependencies=[Depends(verify_internal_aaa_token)],
    summary="Ingest FreeRADIUS rlm_rest accounting event",
)
async def ingest_accounting(
    request: Request,
    payload: dict[str, Any],
    runtime: AppRuntime = Depends(get_runtime),  # noqa: B008
    session: AsyncSession | None = Depends(get_db_session),  # noqa: B008
    aaa_ingest: AccountingIngest = Depends(get_aaa_ingest),  # noqa: B008
) -> AccountingIngestResponse:
    """Normalize FreeRADIUS JSON (hashing MACs in memory) and reconcile ``network_sessions``."""
    if runtime.aaa_tenant_resolver is not None:
        tenant_id = await runtime.aaa_tenant_resolver(payload)
    else:
        tenant_id = await resolve_aaa_tenant_id(
            payload,
            session=session,
            mac_hash_pepper=runtime.settings.mac_hash_pepper.get_secret_value(),
            mac_hash_key_version=runtime.settings.mac_hash_key_version,
        )
    if tenant_id is None:
        raise NotFoundError("Unable to resolve authoritative tenant for accounting event.")

    try:
        event_input = AccountingEventInput.from_freeradius_payload(
            payload,
            tenant_id=tenant_id,
            mac_hash_salt=runtime.settings.mac_hash_pepper.get_secret_value(),
            mac_hash_key_version=runtime.settings.mac_hash_key_version,
            received_at=utc_now(),
        )
    except ValueError as exc:
        raise ValidationError("Invalid FreeRADIUS accounting payload.") from exc

    result = await aaa_ingest.handle(event_input)
    return AccountingIngestResponse(
        acct_event_id=result.accounting_event.acct_event_id,
        match_status=result.accounting_event.match_status,
        deduplicated=result.deduplicated,
        session_updated=result.session_updated,
        session_lifecycle_state=result.session.lifecycle_state if result.session else None,
        session_observation_state=result.session.observation_state if result.session else None,
        quarantine_reason=result.quarantine_reason,
        correlation_id=resolve_request_correlation_id(request),
    )


@router.post(
    "/auth-decision",
    response_model=AuthDecisionResponse,
    dependencies=[Depends(verify_internal_aaa_token)],
    summary="Record RADIUS Access-Accept / Access-Reject decision (INV-1)",
)
async def ingest_auth_decision(
    request: Request,
    body: AuthDecisionRequest,
    runtime: AppRuntime = Depends(get_runtime),  # noqa: B008
    session: AsyncSession | None = Depends(get_db_session),  # noqa: B008
    aaa_ingest: AccountingIngest = Depends(get_aaa_ingest),  # noqa: B008
) -> AuthDecisionResponse:
    """Record RADIUS auth decision while preserving INV-1 (Accept never activates session)."""
    attempt = await lookup_attempt_by_id(body.attempt_id, runtime=runtime, session=session)
    if attempt is None:
        raise NotFoundError("Portal attempt not found.")

    result = await aaa_ingest.handle_auth_decision(
        AuthDecisionInput(
            tenant_id=attempt.tenant_id,
            attempt_id=body.attempt_id,
            decision=body.decision,
            occurred_at=body.occurred_at,
            reason=body.reason,
        )
    )
    return AuthDecisionResponse(
        session_updated=result.session_updated,
        lifecycle_state=result.lifecycle_state,
        correlation_id=resolve_request_correlation_id(request),
    )


__all__ = [
    "AccountingIngestResponse",
    "AuthDecisionRequest",
    "AuthDecisionResponse",
    "router",
    "verify_internal_aaa_token",
]
