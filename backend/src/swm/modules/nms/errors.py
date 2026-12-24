"""Domain errors for the NMS module (SDD §2.4, §5.4; INV-2)."""

from __future__ import annotations

from swm.core.errors import FailClosedError, ForbiddenError


class NmsBindingError(ForbiddenError):
    """Base error for rejected AP/tenant binding resolutions (HTTP 403)."""

    default_message = "Access point binding rejected."


class ApBindingNotFoundError(NmsBindingError):
    """Raised when no matching AP binding exists (never leaks tenant existence)."""

    default_message = "Access point binding not found."


class AmbiguousApBindingError(NmsBindingError):
    """Raised when more than one AP matches a binding (fail-closed)."""

    default_message = "Ambiguous access point binding."


class ApBindingSpoofError(NmsBindingError):
    """Raised when client-supplied context conflicts with server-authoritative binding."""

    default_message = "Access point binding verification failed."


class ApBindingInactiveError(NmsBindingError):
    """Raised when the AP, its location hierarchy, or its tenant is not ACTIVE."""

    default_message = "Access point or tenant is not active."


class UnsafeApConfigurationError(FailClosedError):
    """Raised when server-side AP or location configuration is unsafe or malformed (HTTP 503)."""

    default_message = "Access point configuration is unsafe under fail-closed policy."


__all__ = [
    "AmbiguousApBindingError",
    "ApBindingInactiveError",
    "ApBindingNotFoundError",
    "ApBindingSpoofError",
    "NmsBindingError",
    "UnsafeApConfigurationError",
]
