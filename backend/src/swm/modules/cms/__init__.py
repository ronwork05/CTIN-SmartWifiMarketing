"""CMS module: deterministic campaign resolution and safety validation."""

from swm.modules.cms.errors import (
    CampaignResolutionError,
    DefaultCampaignMissingError,
    UnsafeCampaignConfigError,
)
from swm.modules.cms.models import (
    TARGET_SCOPE_RANKS,
    CampaignCandidateRecord,
    CampaignTargetApProtocol,
    CampaignTargetContext,
    ResolvedCampaign,
    TargetScopeKind,
    TargetSpecificity,
)
from swm.modules.cms.repository import CampaignRepository, SqlAlchemyCampaignRepository
from swm.modules.cms.resolver import (
    CampaignResolver,
    is_schedule_active,
    load_iana_timezone,
    match_target_scope,
    validate_campaign_safety,
)

__all__ = [
    "TARGET_SCOPE_RANKS",
    "CampaignCandidateRecord",
    "CampaignRepository",
    "CampaignResolutionError",
    "CampaignResolver",
    "CampaignTargetApProtocol",
    "CampaignTargetContext",
    "DefaultCampaignMissingError",
    "ResolvedCampaign",
    "SqlAlchemyCampaignRepository",
    "TargetScopeKind",
    "TargetSpecificity",
    "UnsafeCampaignConfigError",
    "is_schedule_active",
    "load_iana_timezone",
    "match_target_scope",
    "validate_campaign_safety",
]
