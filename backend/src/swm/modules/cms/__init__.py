"""CMS module: deterministic campaign resolution and safety validation."""

from swm.modules.cms.admin_models import (
    CampaignRecordData,
    CampaignRevisionRecordData,
    CampaignRevisionView,
    CampaignSummaryView,
    RedirectAllowlistView,
    RedirectRevisionResult,
)
from swm.modules.cms.admin_repository import (
    REDIRECT_ALLOWLIST_AUDIT_ACTION,
    CmsAdminRepository,
    InMemoryCmsAdminRepository,
    SqlAlchemyCmsAdminRepository,
)
from swm.modules.cms.admin_service import (
    CmsAdminService,
    resolve_default_redirect_hosts,
    validate_allowed_redirect_hosts,
    validate_redirect_after_connect_url,
)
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
    "REDIRECT_ALLOWLIST_AUDIT_ACTION",
    "TARGET_SCOPE_RANKS",
    "CampaignCandidateRecord",
    "CampaignRecordData",
    "CampaignRepository",
    "CampaignResolutionError",
    "CampaignResolver",
    "CampaignRevisionRecordData",
    "CampaignRevisionView",
    "CampaignSummaryView",
    "CampaignTargetApProtocol",
    "CampaignTargetContext",
    "CmsAdminRepository",
    "CmsAdminService",
    "DefaultCampaignMissingError",
    "InMemoryCmsAdminRepository",
    "RedirectAllowlistView",
    "RedirectRevisionResult",
    "ResolvedCampaign",
    "SqlAlchemyCampaignRepository",
    "SqlAlchemyCmsAdminRepository",
    "TargetScopeKind",
    "TargetSpecificity",
    "UnsafeCampaignConfigError",
    "is_schedule_active",
    "load_iana_timezone",
    "match_target_scope",
    "resolve_default_redirect_hosts",
    "validate_allowed_redirect_hosts",
    "validate_campaign_safety",
    "validate_redirect_after_connect_url",
]
