"""NMS module: server-authoritative tenant, location, AP binding, and soft CRUD inventory."""

from swm.modules.nms.config import DEFAULT_SESSION_STALE_SECONDS, NmsConfig, resolve_nms_config
from swm.modules.nms.errors import (
    AmbiguousApBindingError,
    ApBindingInactiveError,
    ApBindingNotFoundError,
    ApBindingSpoofError,
    NmsBindingError,
    UnsafeApConfigurationError,
)
from swm.modules.nms.inventory_models import (
    LOCATION_TYPE_RANK,
    RUNBOOK_TIER2_REF,
    AccessPointEntity,
    AccessPointView,
    ApObservationSummary,
    ApSessionsPage,
    ApSessionView,
    CapabilityMatrixView,
    LocationEntity,
    LocationListResult,
    LocationTreeNode,
    NmsSessionRecord,
    VendorCatalogEntry,
    classify_nms_session_observation,
    mask_mac_hash,
)
from swm.modules.nms.inventory_repository import (
    InMemoryNmsInventoryRepository,
    NmsInventoryRepository,
    SqlAlchemyNmsInventoryRepository,
)
from swm.modules.nms.inventory_service import NmsInventoryService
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
    "DEFAULT_SESSION_STALE_SECONDS",
    "LOCATION_TYPE_RANK",
    "RUNBOOK_TIER2_REF",
    "AccessPointEntity",
    "AccessPointRecord",
    "AccessPointView",
    "AmbiguousApBindingError",
    "ApBindingBundle",
    "ApBindingInactiveError",
    "ApBindingNotFoundError",
    "ApBindingSpoofError",
    "ApObservationSummary",
    "ApRegistry",
    "ApRepository",
    "ApSessionView",
    "ApSessionsPage",
    "CapabilityMatrixView",
    "InMemoryNmsInventoryRepository",
    "LocationEntity",
    "LocationListResult",
    "LocationRecord",
    "LocationTreeNode",
    "NmsBindingError",
    "NmsConfig",
    "NmsInventoryRepository",
    "NmsInventoryService",
    "NmsSessionRecord",
    "ResolvedApContext",
    "SqlAlchemyApRepository",
    "SqlAlchemyNmsInventoryRepository",
    "TenantRecord",
    "UnsafeApConfigurationError",
    "VendorCatalogEntry",
    "classify_nms_session_observation",
    "mask_mac_hash",
    "resolve_nms_config",
    "validate_allowed_grant_hosts",
]
