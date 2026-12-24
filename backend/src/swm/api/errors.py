"""Global Fail-Closed exception handlers and SDD §5.4 error envelope mapping."""

from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from swm.core.errors import ErrorCode, FailClosedError, SwmError
from swm.core.logging import get_correlation_id

logger = logging.getLogger("swm.api.errors")

_SSR_PORTAL_PATHS = frozenset({"/portal", "/portal/decision"})

_HTTP_STATUS_TO_CODE: dict[int, ErrorCode] = {
    400: ErrorCode.VALIDATION,
    401: ErrorCode.UNAUTHENTICATED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.VALIDATION,
    409: ErrorCode.CONFLICT,
    422: ErrorCode.VALIDATION,
    429: ErrorCode.RATE_LIMIT,
    501: ErrorCode.NOT_SUPPORTED,
    504: ErrorCode.TIMEOUT,
}

_SAFE_HTTP_MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.VALIDATION: "Input validation failed.",
    ErrorCode.UNAUTHENTICATED: "Authentication required.",
    ErrorCode.FORBIDDEN: "Access forbidden.",
    ErrorCode.NOT_FOUND: "Resource not found.",
    ErrorCode.CONFLICT: "Resource state conflict.",
    ErrorCode.NOT_SUPPORTED: "Operation is not supported by device capability.",
    ErrorCode.RATE_LIMIT: "Rate limit exceeded.",
    ErrorCode.TIMEOUT: "Operation timed out.",
    ErrorCode.FAIL_CLOSED: "Access denied under fail-closed policy.",
}


def resolve_request_correlation_id(request: Request) -> str:
    """Return request correlation_id from state, logging context, or a fresh UUID."""
    state_corr = getattr(request.state, "correlation_id", None)
    if isinstance(state_corr, str) and state_corr.strip():
        return state_corr.strip()
    ctx_corr = get_correlation_id()
    if ctx_corr is not None and ctx_corr.strip():
        return ctx_corr.strip()
    return str(uuid.uuid4())


def _prefers_html_error(request: Request) -> bool:
    if request.url.path not in _SSR_PORTAL_PATHS:
        return False
    accept = request.headers.get("accept", "").strip().lower()
    if not accept or accept.startswith("application/json"):
        return False
    return "text/html" in accept


def _build_error_response(
    request: Request,
    *,
    code: ErrorCode,
    message: str,
    http_status: int,
) -> Response:
    correlation_id = resolve_request_correlation_id(request)
    if _prefers_html_error(request):
        runtime = getattr(request.app.state, "runtime", None)
        templates = getattr(runtime, "templates", None)
        if isinstance(templates, Jinja2Templates):
            return templates.TemplateResponse(
                request,
                "cp1_error.html",
                {
                    "error_code": code.value,
                    "http_status": http_status,
                    "correlation_id": correlation_id,
                    "message": message,
                },
                status_code=http_status,
            )

    envelope = SwmError(message, code=code, http_status=http_status).to_dict(correlation_id)
    return JSONResponse(status_code=http_status, content=envelope)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach Fail-Closed SDD §5.4 exception handlers to the FastAPI application."""

    async def _handle_swm_error(request: Request, exc: Exception) -> Response:
        swm_exc = exc if isinstance(exc, SwmError) else FailClosedError()
        return _build_error_response(
            request,
            code=swm_exc.code,
            message=swm_exc.message,
            http_status=swm_exc.http_status,
        )

    async def _handle_validation_error(request: Request, exc: Exception) -> Response:
        _ = exc
        return _build_error_response(
            request,
            code=ErrorCode.VALIDATION,
            message="Input validation failed.",
            http_status=400,
        )

    async def _handle_http_exception(request: Request, exc: Exception) -> Response:
        if not isinstance(exc, StarletteHTTPException):
            return _build_error_response(
                request,
                code=ErrorCode.FAIL_CLOSED,
                message=_SAFE_HTTP_MESSAGES[ErrorCode.FAIL_CLOSED],
                http_status=503,
            )
        code = _HTTP_STATUS_TO_CODE.get(exc.status_code, ErrorCode.FAIL_CLOSED)
        status_code = exc.status_code if code != ErrorCode.FAIL_CLOSED else 503
        return _build_error_response(
            request,
            code=code,
            message=_SAFE_HTTP_MESSAGES.get(code, _SAFE_HTTP_MESSAGES[ErrorCode.FAIL_CLOSED]),
            http_status=status_code,
        )

    async def _handle_unexpected_error(request: Request, exc: Exception) -> Response:
        logger.exception(
            "Unhandled exception intercepted by fail-closed handler",
            exc_info=exc,
            extra={"path": request.url.path, "method": request.method},
        )
        return _build_error_response(
            request,
            code=ErrorCode.FAIL_CLOSED,
            message="Access denied under fail-closed policy.",
            http_status=503,
        )

    app.add_exception_handler(SwmError, _handle_swm_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(Exception, _handle_unexpected_error)


__all__ = ["register_exception_handlers", "resolve_request_correlation_id"]
