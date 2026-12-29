"""Captive Portal HTTP endpoints (SDD §5.1, INV-1..5)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from swm.api.deps import (
    AppRuntime,
    get_db_session,
    get_event_ingest,
    get_portal_service,
    get_runtime,
    lookup_attempt_by_id,
)
from swm.api.errors import resolve_request_correlation_id
from swm.core.errors import (
    FailClosedError,
    ForbiddenError,
    TokenExpiredError,
    UnauthenticatedError,
    ValidationError,
)
from swm.core.security import constant_time_equals, hash_token
from swm.core.time import ensure_utc, utc_now
from swm.db.enums import (
    AnalyticsEventSource,
    AnalyticsEventType,
    PortalAttemptStatus,
    SessionLifecycleState,
    SessionObservationState,
)
from swm.modules.analytics import EventIngest, EventInput
from swm.modules.delivery import (
    PortalDecisionChoice,
    PortalDecisionInput,
    PortalService,
    PortalStatusResult,
)

router = APIRouter(tags=["portal"])


class PortalClientEventRequest(BaseModel):
    """Non-PII client analytics beacon schema for ``POST /portal/event`` (SDD §5.1)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    attempt_id: UUID
    attempt_token: str = Field(..., min_length=1, max_length=256, repr=False)
    event_id: str = Field(..., min_length=1, max_length=160)
    event_type: Literal["IMPRESSION", "CLICK", "ERROR"]
    occurred_at: datetime | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("occurred_at")
    @classmethod
    def _validate_occurred_at_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return ensure_utc(value)


class PortalClientEventResponse(BaseModel):
    """Response schema for ``POST /portal/event``."""

    model_config = ConfigDict(frozen=True)

    event_id: UUID
    status: str
    deduplicated: bool
    correlation_id: str


class PortalStatusResponse(BaseModel):
    """Response schema for ``GET /portal/status/{attempt_id}`` (INV-1)."""

    model_config = ConfigDict(frozen=True)

    attempt_id: UUID
    attempt_status: PortalAttemptStatus
    session_id: UUID | None = None
    session_lifecycle_state: SessionLifecycleState | None = None
    session_observation_state: SessionObservationState | None = None
    connected: bool
    expires_at: datetime
    started_at: datetime | None = None
    ended_at: datetime | None = None
    last_observed_at: datetime | None = None
    correlation_id: str
    checked_at: datetime

    @classmethod
    def from_result(cls, result: PortalStatusResult) -> PortalStatusResponse:
        return cls(
            attempt_id=result.attempt_id,
            attempt_status=result.attempt_status,
            session_id=result.session_id,
            session_lifecycle_state=result.session_lifecycle_state,
            session_observation_state=result.session_observation_state,
            connected=result.connected,
            expires_at=result.expires_at,
            started_at=result.started_at,
            ended_at=result.ended_at,
            last_observed_at=result.last_observed_at,
            correlation_id=result.correlation_id,
            checked_at=result.checked_at,
        )


def _extract_entry_template_vars(flow_config: Mapping[str, Any]) -> dict[str, str]:
    extracted: dict[str, str] = {}
    for key in (
        "brand_name",
        "welcome_title",
        "welcome_message",
        "terms_title",
        "terms_text",
        "terms_version",
        "accept_label",
        "decline_label",
        "ssid",
    ):
        val = flow_config.get(key)
        if isinstance(val, str) and val.strip():
            extracted[key] = val.strip()

    raw_documents = flow_config.get("documents")
    documents = raw_documents if isinstance(raw_documents, Mapping) else {}
    steps = flow_config.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, Mapping):
                continue
            step_type = step.get("type")
            if step_type == "text" and "welcome_message" not in extracted:
                step_text = step.get("text")
                if isinstance(step_text, str) and step_text.strip():
                    extracted["welcome_message"] = step_text.strip()
            elif step_type == "consent":
                doc_ref = step.get("doc_version_ref")
                if isinstance(doc_ref, str) and doc_ref.strip():
                    clean_ref = doc_ref.strip()
                    if "terms_version" not in extracted:
                        extracted["terms_version"] = clean_ref
                    if "terms_text" not in extracted:
                        doc_entry = documents.get(clean_ref)
                        if isinstance(doc_entry, Mapping):
                            doc_text = doc_entry.get("text")
                            if isinstance(doc_text, str) and doc_text.strip():
                                extracted["terms_text"] = doc_text.strip()
            elif step_type == "button_connect" and "accept_label" not in extracted:
                label = step.get("label")
                if isinstance(label, str) and label.strip():
                    extracted["accept_label"] = label.strip()
    return extracted


def _wants_json_response(request: Request) -> bool:
    accept = request.headers.get("accept", "").strip().lower()
    return accept.startswith("application/json")


@router.head("/portal", include_in_schema=False)
async def portal_entry_head() -> Response:
    """Reject HEAD probes on /portal so preflight requests never create phantom attempts."""
    return Response(status_code=405, headers={"Allow": "GET"})


@router.get("/portal", response_class=HTMLResponse, summary="Captive Portal entry (SSR)")
async def portal_entry(
    request: Request,
    runtime: AppRuntime = Depends(get_runtime),  # noqa: B008
    portal_service: PortalService = Depends(get_portal_service),  # noqa: B008
) -> Response:
    """Verify AP redirect via VendorAdapter, create RENDERED attempt, and render SSR page."""
    corr_id = resolve_request_correlation_id(request)
    result = await portal_service.enter(
        dict(request.query_params),
        dict(request.headers),
        correlation_id=corr_id,
    )

    context: dict[str, Any] = _extract_entry_template_vars(result.portal_flow_config)
    context.update(
        {
            "lang": (result.locale.split("-", 1)[0] if result.locale else "vi") or "vi",
            "attempt_id": str(result.attempt_id),
            "attempt_token": result.attempt_token,
            "csrf_token": result.csrf_token,
            "correlation_id": result.correlation_id,
        }
    )
    return runtime.templates.TemplateResponse(request, "cp1_entry.html", context, status_code=200)


@router.post("/portal/decision", summary="Submit portal consent decision (ACCEPT/DECLINE)")
async def portal_decision(
    request: Request,
    runtime: AppRuntime = Depends(get_runtime),  # noqa: B008
    portal_service: PortalService = Depends(get_portal_service),  # noqa: B008
) -> Response:
    """Process one-time CSRF + attempt_token decision atomically under INV-1 & INV-2."""
    content_type = request.headers.get("content-type", "").lower()
    raw_data: dict[str, Any]
    if "application/json" in content_type:
        try:
            parsed_json = await request.json()
        except Exception as exc:
            raise ValidationError("Invalid JSON request body.") from exc
        if not isinstance(parsed_json, Mapping):
            raise ValidationError("Decision payload must be a JSON object.")
        raw_data = dict(parsed_json)
    else:
        try:
            form = await request.form()
        except Exception as exc:
            raise ValidationError("Invalid form request body.") from exc
        raw_data = {key: value for key, value in form.multi_items() if isinstance(value, str)}

    corr_id = resolve_request_correlation_id(request)
    try:
        decision_input = PortalDecisionInput(
            attempt_id=raw_data.get("attempt_id"),  # type: ignore[arg-type]
            attempt_token=raw_data.get("attempt_token", ""),
            csrf_token=raw_data.get("csrf_token", ""),
            decision=raw_data.get("decision", ""),
            correlation_id=corr_id,
        )
    except PydanticValidationError as exc:
        raise ValidationError("Invalid portal decision input.") from exc

    result = await portal_service.decide(decision_input)

    if result.decision == PortalDecisionChoice.DECLINE:
        decline_action = result.decline_action
        if _wants_json_response(request):
            return JSONResponse(
                status_code=200,
                content={
                    "attempt_id": str(result.attempt_id),
                    "status": result.status.value,
                    "decision": result.decision.value,
                    "message_key": decline_action.message_key if decline_action else None,
                    "retry_allowed": decline_action.retry_allowed if decline_action else True,
                    "correlation_id": result.correlation_id,
                },
            )
        return runtime.templates.TemplateResponse(
            request,
            "cp1_declined.html",
            {
                "attempt_id": str(result.attempt_id),
                "correlation_id": result.correlation_id,
                "message_key": decline_action.message_key if decline_action else None,
                "retry_allowed": decline_action.retry_allowed if decline_action else True,
            },
            status_code=200,
        )

    grant_action = result.grant_action
    if grant_action is None:
        raise FailClosedError("Grant action unavailable under fail-closed policy.")

    if _wants_json_response(request):
        return JSONResponse(
            status_code=200,
            content={
                "attempt_id": str(result.attempt_id),
                "status": result.status.value,
                "decision": result.decision.value,
                "session_id": str(result.session_id) if result.session_id else None,
                "session_lifecycle_state": (
                    result.session_lifecycle_state.value if result.session_lifecycle_state else None
                ),
                "grant_method": grant_action.method.value,
                "grant_target_host": grant_action.target.host,
                "correlation_id": result.correlation_id,
            },
        )

    request.state.csp_form_action_origin = f"https://{grant_action.target.host}"
    return runtime.templates.TemplateResponse(
        request,
        "cp1_grant_post.html",
        {
            "attempt_id": str(result.attempt_id),
            "correlation_id": result.correlation_id,
            "grant_action": grant_action,
            "target": grant_action.target,
            "fields": grant_action.fields,
        },
        status_code=200,
    )


@router.post(
    "/portal/event",
    status_code=202,
    response_model=PortalClientEventResponse,
    summary="Ingest non-PII client analytics event",
)
async def portal_event(
    request: Request,
    body: PortalClientEventRequest,
    runtime: AppRuntime = Depends(get_runtime),  # noqa: B008
    session: AsyncSession | None = Depends(get_db_session),  # noqa: B008
    event_ingest: EventIngest = Depends(get_event_ingest),  # noqa: B008
) -> PortalClientEventResponse:
    """Authenticate client beacon via attempt token, derive tenant server-side, and dedupe."""
    attempt = await lookup_attempt_by_id(body.attempt_id, runtime=runtime, session=session)
    normalized_token = body.attempt_token.strip()
    if (
        attempt is None
        or not normalized_token
        or not constant_time_equals(attempt.token_hash, hash_token(normalized_token))
    ):
        raise ForbiddenError("Invalid portal attempt credentials.")

    if attempt.status not in {
        PortalAttemptStatus.RENDERED,
        PortalAttemptStatus.CONSENTED,
        PortalAttemptStatus.GRANT_INITIATED,
    }:
        raise TokenExpiredError("Portal attempt is no longer active for client events.")
    if attempt.expires_at <= utc_now():
        raise TokenExpiredError("Portal attempt token has expired.")

    location_id: UUID | None = None
    raw_loc = attempt.entry_vendor_context_redacted.get("location_id")
    if isinstance(raw_loc, str):
        try:
            location_id = uuid.UUID(raw_loc)
        except ValueError:
            location_id = None

    recorded = await event_ingest.record(
        EventInput(
            tenant_id=attempt.tenant_id,
            source=AnalyticsEventSource.CLIENT,
            source_event_id=body.event_id,
            event_type=AnalyticsEventType(body.event_type),
            source_channel=attempt.source_channel,
            occurred_at=body.occurred_at,
            attempt_id=attempt.attempt_id,
            campaign_revision_id=attempt.campaign_revision_id,
            location_id=location_id,
            ap_id=attempt.ap_id,
            payload=body.payload,
        )
    )
    return PortalClientEventResponse(
        event_id=recorded.event.event_id,
        status=recorded.event.status.value,
        deduplicated=recorded.deduplicated,
        correlation_id=resolve_request_correlation_id(request),
    )


@router.get(
    "/portal/status/{attempt_id}",
    response_model=PortalStatusResponse,
    summary="Check portal attempt and session status",
)
async def portal_status(
    attempt_id: UUID,
    x_attempt_token: str | None = Header(default=None, alias="X-Attempt-Token"),
    portal_service: PortalService = Depends(get_portal_service),  # noqa: B008
) -> PortalStatusResponse:
    """Return attempt and session status; ``connected=True`` iff ACTIVE (INV-1)."""
    if x_attempt_token is None or not x_attempt_token.strip():
        raise UnauthenticatedError("Missing portal attempt token.")
    result = await portal_service.get_status(attempt_id, attempt_token=x_attempt_token.strip())
    return PortalStatusResponse.from_result(result)


__all__ = [
    "PortalClientEventRequest",
    "PortalClientEventResponse",
    "PortalStatusResponse",
    "router",
]
