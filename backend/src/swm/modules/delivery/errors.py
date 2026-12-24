"""Domain errors for the delivery module (SDD §2.1, §2.4, §5.4; INV-2)."""

from __future__ import annotations

from swm.core.errors import (
    ConflictError,
    FailClosedError,
    ForbiddenError,
    NotFoundError,
    TokenExpiredError,
)


class DeliveryError(FailClosedError):
    """Base fail-closed error for unexpected delivery runtime failures (HTTP 503)."""

    default_message = "Portal delivery failed under fail-closed policy."


class InvalidStateTransitionError(ConflictError):
    """Raised when an invalid portal_attempts state transition is attempted (HTTP 409)."""

    default_message = "Invalid portal attempt state transition."


class CsrfValidationError(ForbiddenError):
    """Raised when attempt-bound CSRF verification fails (HTTP 403)."""

    default_message = "CSRF validation failed."


class AttemptExpiredError(TokenExpiredError):
    """Raised when a portal attempt has exceeded its TTL (HTTP 403)."""

    default_message = "Portal attempt token expired."


class AttemptReplayError(TokenExpiredError):
    """Raised when a one-time attempt token is replayed or already consumed (HTTP 403)."""

    default_message = "Portal attempt token expired or already consumed."


class AttemptNotFoundError(NotFoundError):
    """Raised when a portal attempt cannot be found or is inaccessible (HTTP 404)."""

    default_message = "Portal attempt not found."


__all__ = [
    "AttemptExpiredError",
    "AttemptNotFoundError",
    "AttemptReplayError",
    "CsrfValidationError",
    "DeliveryError",
    "InvalidStateTransitionError",
]
