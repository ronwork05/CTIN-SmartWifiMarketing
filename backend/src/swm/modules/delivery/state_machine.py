"""Pure state machine rules for ``portal_attempts.status`` (SDD §2.1)."""

from __future__ import annotations

from swm.db.enums import PORTAL_ATTEMPT_ALLOWED_TRANSITIONS, PortalAttemptStatus
from swm.modules.delivery.errors import InvalidStateTransitionError

TERMINAL_ATTEMPT_STATUSES: frozenset[PortalAttemptStatus] = frozenset(
    {
        PortalAttemptStatus.DECLINED,
        PortalAttemptStatus.GRANT_INITIATED,
        PortalAttemptStatus.EXPIRED,
        PortalAttemptStatus.ERROR,
    }
)

EXPIRABLE_ATTEMPT_STATUSES: frozenset[PortalAttemptStatus] = frozenset(
    {
        PortalAttemptStatus.INIT,
        PortalAttemptStatus.RENDERED,
    }
)

ERRORABLE_ATTEMPT_STATUSES: frozenset[PortalAttemptStatus] = frozenset(
    {
        PortalAttemptStatus.INIT,
        PortalAttemptStatus.RENDERED,
        PortalAttemptStatus.CONSENTED,
    }
)


def can_transition(current: PortalAttemptStatus, target: PortalAttemptStatus) -> bool:
    """Return True if transitioning ``current -> target`` is permitted by SDD §2.1."""
    allowed = PORTAL_ATTEMPT_ALLOWED_TRANSITIONS.get(current, frozenset())
    return target in allowed


def assert_transition(current: PortalAttemptStatus, target: PortalAttemptStatus) -> None:
    """Raise ``InvalidStateTransitionError`` unless ``current -> target`` is permitted."""
    if not can_transition(current, target):
        raise InvalidStateTransitionError(
            f"Portal attempt transition '{current.value}' -> '{target.value}' is not allowed."
        )


def is_terminal(status: PortalAttemptStatus) -> bool:
    """Return True if ``status`` is a terminal portal attempt state."""
    return status in TERMINAL_ATTEMPT_STATUSES


__all__ = [
    "ERRORABLE_ATTEMPT_STATUSES",
    "EXPIRABLE_ATTEMPT_STATUSES",
    "TERMINAL_ATTEMPT_STATUSES",
    "assert_transition",
    "can_transition",
    "is_terminal",
]
