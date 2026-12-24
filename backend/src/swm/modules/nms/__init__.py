"""NMS module: server-authoritative tenant, location, and AP binding resolution."""

from swm.modules.nms.errors import (
    AmbiguousApBindingError,
    ApBindingInactiveError,
    ApBindingNotFoundError,
    ApBindingSpoofError,
    NmsBindingError,
    UnsafeApConfigurationError,
)
from swm.modules.nms.models import (
    AccessPointRecord,
    ApBindingBundle,
    LocationRecord,
    ResolvedApContext,
    TenantRecord,
)
from swm.modules.nms.repository import ApRepository, SqlAlchemyApRepository
from swm.modules.nms.service import ApRegistry, validate_allowed_grant_hosts

__all__ = [
    "AccessPointRecord",
    "AmbiguousApBindingError",
    "ApBindingBundle",
    "ApBindingInactiveError",
    "ApBindingNotFoundError",
    "ApBindingSpoofError",
    "ApRegistry",
    "ApRepository",
    "LocationRecord",
    "NmsBindingError",
    "ResolvedApContext",
    "SqlAlchemyApRepository",
    "TenantRecord",
    "UnsafeApConfigurationError",
    "validate_allowed_grant_hosts",
]
