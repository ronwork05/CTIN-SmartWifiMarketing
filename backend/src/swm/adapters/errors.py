"""Adapter error taxonomy (Planning/04 §2.1) — Fail-Closed, never interpreted as success."""

from __future__ import annotations

from swm.core.errors import AdapterError, ErrorCode


class AdapterValidationError(AdapterError):
    """Entry request is malformed or missing parameters (HTTP 400)."""

    default_code = ErrorCode.VALIDATION
    default_message = "Vendor portal entry parameters are missing or invalid."


class InvalidGrantTargetError(AdapterError):
    """Grant host not in allowlist or not https (HTTP 403, INV-2)."""

    default_code = ErrorCode.FORBIDDEN
    default_message = "Grant target is not an allowed HTTPS host."


class AdapterNotSupportedError(AdapterError):
    """Operation is UNSUPPORTED/UNKNOWN for this adapter (HTTP 501, INV-3)."""

    default_code = ErrorCode.NOT_SUPPORTED
    default_message = "Operation is not supported by this vendor adapter."

    def __init__(
        self,
        message: str | None = None,
        *,
        vendor_code: str | None = None,
        operation: str | None = None,
        capability_state: str | None = None,
        code: ErrorCode | None = None,
        http_status: int | None = None,
    ) -> None:
        self.vendor_code = vendor_code
        self.operation = operation
        self.capability_state = capability_state
        if message is None and operation is not None:
            parts = [f"Operation '{operation}' is not supported"]
            if vendor_code:
                parts.append(f"by adapter '{vendor_code}'")
            if capability_state:
                parts.append(f"(capability state: {capability_state})")
            message = " ".join(parts) + "."
        super().__init__(message, code=code, http_status=http_status)


class AdapterIntegrationError(AdapterError):
    """Vendor integration failed or timed out (HTTP 503)."""

    default_code = ErrorCode.ADAPTER_ERROR
    default_message = "Vendor adapter integration failed or timed out."


class AdapterUnreachableError(AdapterError):
    """Vendor target unreachable (HTTP 503)."""

    default_code = ErrorCode.UNREACHABLE
    default_message = "Vendor target is unreachable."


class AdapterNotFoundError(AdapterError):
    """No adapter registered for the requested vendor_code (HTTP 404)."""

    default_code = ErrorCode.NOT_FOUND
    default_message = "Requested vendor adapter is not registered."


class AdapterRegistrationError(AdapterError):
    """Adapter registration rejected (Fail-Closed, HTTP 503)."""

    default_code = ErrorCode.FAIL_CLOSED
    default_message = "Vendor adapter registration rejected."


class MockAdapterDisallowedError(AdapterRegistrationError):
    """`mock` adapter used outside dev/ci (Planning/04 §4)."""

    default_code = ErrorCode.FAIL_CLOSED
    default_message = "Mock vendor adapter is disallowed outside dev/ci environments."


__all__ = [
    "AdapterError",
    "AdapterIntegrationError",
    "AdapterNotFoundError",
    "AdapterNotSupportedError",
    "AdapterRegistrationError",
    "AdapterUnreachableError",
    "AdapterValidationError",
    "InvalidGrantTargetError",
    "MockAdapterDisallowedError",
]
