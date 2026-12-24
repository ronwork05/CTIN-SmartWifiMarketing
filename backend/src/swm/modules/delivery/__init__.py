"""Delivery module: Portal Runtime, atomic state machine, and anti-replay (SDD §2)."""

from __future__ import annotations

from swm.modules.delivery.errors import (
    AttemptExpiredError,
    AttemptNotFoundError,
    AttemptReplayError,
    CsrfValidationError,
    DeliveryError,
    InvalidStateTransitionError,
)
from swm.modules.delivery.models import (
    AtomicAttemptUpdateResult,
    NetworkSessionRecord,
    PortalAttemptRecord,
    PortalDecisionChoice,
    PortalDecisionInput,
    PortalDecisionResult,
    PortalEntryResult,
    PortalStatusResult,
)
from swm.modules.delivery.repository import (
    DeliveryRepository,
    InMemoryDeliveryRepository,
    SqlAlchemyDeliveryRepository,
)
from swm.modules.delivery.service import PortalService
from swm.modules.delivery.state_machine import (
    ERRORABLE_ATTEMPT_STATUSES,
    EXPIRABLE_ATTEMPT_STATUSES,
    TERMINAL_ATTEMPT_STATUSES,
    assert_transition,
    can_transition,
    is_terminal,
)

__all__ = [
    "ERRORABLE_ATTEMPT_STATUSES",
    "EXPIRABLE_ATTEMPT_STATUSES",
    "TERMINAL_ATTEMPT_STATUSES",
    "AtomicAttemptUpdateResult",
    "AttemptExpiredError",
    "AttemptNotFoundError",
    "AttemptReplayError",
    "CsrfValidationError",
    "DeliveryError",
    "DeliveryRepository",
    "InMemoryDeliveryRepository",
    "InvalidStateTransitionError",
    "NetworkSessionRecord",
    "PortalAttemptRecord",
    "PortalDecisionChoice",
    "PortalDecisionInput",
    "PortalDecisionResult",
    "PortalEntryResult",
    "PortalService",
    "PortalStatusResult",
    "SqlAlchemyDeliveryRepository",
    "assert_transition",
    "can_transition",
    "is_terminal",
]
