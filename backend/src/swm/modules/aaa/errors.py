"""Domain errors for the RADIUS/AAA accounting and reconciliation module."""

from __future__ import annotations

from swm.core.errors import ConflictError, ValidationError

__all__ = [
    "InvalidAccountingEventError",
    "SessionConcurrencyError",
]


class InvalidAccountingEventError(ValidationError):
    """Raised when an incoming AAA accounting or auth payload fails validation."""

    default_message = "Invalid AAA accounting event payload."


class SessionConcurrencyError(ConflictError):
    """Raised on optimistic concurrency (row_version) conflict updating a network session."""

    default_message = "Network session was concurrently modified."
