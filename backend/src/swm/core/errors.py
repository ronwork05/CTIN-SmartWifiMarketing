"""Standardized error codes, HTTP mappings, and JSON error envelopes (SDD §5.4)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class ErrorCode(StrEnum):
    """Canonical SWM error codes (SDD §5.4)."""

    VALIDATION = "VALIDATION"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    RATE_LIMIT = "RATE_LIMIT"
    UNREACHABLE = "UNREACHABLE"
    TIMEOUT = "TIMEOUT"
    ADAPTER_ERROR = "ADAPTER_ERROR"
    TOKEN_EXPIRED = "TOKEN_EXPIRED"  # noqa: S105
    FAIL_CLOSED = "FAIL_CLOSED"


ERROR_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION: 400,
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.CONFLICT: 409,
    ErrorCode.NOT_SUPPORTED: 501,
    ErrorCode.RATE_LIMIT: 429,
    ErrorCode.UNREACHABLE: 503,
    ErrorCode.TIMEOUT: 504,
    ErrorCode.ADAPTER_ERROR: 503,
    ErrorCode.TOKEN_EXPIRED: 403,
    ErrorCode.FAIL_CLOSED: 503,
}


class ErrorDetail(BaseModel):
    """Inner error payload matching SDD §5."""

    model_config = ConfigDict(frozen=True)

    code: ErrorCode
    message: str
    correlation_id: str


class ErrorEnvelope(BaseModel):
    """Top-level JSON error response envelope matching SDD §5."""

    model_config = ConfigDict(frozen=True)

    error: ErrorDetail


class SwmError(Exception):
    """Base domain/application error mapped deterministically to ErrorEnvelope."""

    default_code: ErrorCode = ErrorCode.FAIL_CLOSED
    default_message: str = "Request rejected by fail-closed policy."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: ErrorCode | None = None,
        http_status: int | None = None,
        rollback_required: bool = False,
    ) -> None:
        self.code: ErrorCode = code or self.default_code
        self.message: str = message or self.default_message
        self.http_status: int = (
            http_status if http_status is not None else ERROR_HTTP_STATUS[self.code]
        )
        self.rollback_required: bool = rollback_required
        super().__init__(self.message)

    def to_envelope(self, correlation_id: str) -> ErrorEnvelope:
        """Build SDD §5 ErrorEnvelope with correlation_id."""
        return ErrorEnvelope(
            error=ErrorDetail(
                code=self.code,
                message=self.message,
                correlation_id=correlation_id,
            )
        )

    def to_dict(self, correlation_id: str) -> dict[str, dict[str, str]]:
        """Serialize error envelope to plain JSON-compatible dict."""
        return self.to_envelope(correlation_id).model_dump(mode="json")


class ValidationError(SwmError):
    default_code = ErrorCode.VALIDATION
    default_message = "Input validation failed."


class UnauthenticatedError(SwmError):
    default_code = ErrorCode.UNAUTHENTICATED
    default_message = "Authentication required."


class ForbiddenError(SwmError):
    default_code = ErrorCode.FORBIDDEN
    default_message = "Access forbidden."


class NotFoundError(SwmError):
    default_code = ErrorCode.NOT_FOUND
    default_message = "Resource not found."


class ConflictError(SwmError):
    default_code = ErrorCode.CONFLICT
    default_message = "Resource state conflict."


class NotSupportedError(SwmError):
    default_code = ErrorCode.NOT_SUPPORTED
    default_message = "Operation is not supported by device capability."


class RateLimitError(SwmError):
    default_code = ErrorCode.RATE_LIMIT
    default_message = "Rate limit exceeded."


class UnreachableError(SwmError):
    default_code = ErrorCode.UNREACHABLE
    default_message = "Upstream target is unreachable."


class TimeoutError(SwmError):
    default_code = ErrorCode.TIMEOUT
    default_message = "Operation timed out."


class AdapterError(SwmError):
    default_code = ErrorCode.ADAPTER_ERROR
    default_message = "Vendor adapter execution failed."


class TokenExpiredError(SwmError):
    default_code = ErrorCode.TOKEN_EXPIRED
    default_message = "Portal attempt token expired or already consumed."


class FailClosedError(SwmError):
    default_code = ErrorCode.FAIL_CLOSED
    default_message = "Access denied under fail-closed policy."
