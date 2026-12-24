"""Domain errors for the CMS module (SDD §4.3, §5.4; INV-2)."""

from __future__ import annotations

from swm.core.errors import FailClosedError


class CampaignResolutionError(FailClosedError):
    """Base fail-closed error raised when campaign resolution cannot safely succeed."""

    default_message = "Unable to resolve a safe active campaign."


class DefaultCampaignMissingError(CampaignResolutionError):
    """Raised when no direct campaign matches and no active Default Campaign fallback exists."""

    default_message = "No matching campaign and no active Default Campaign fallback."


class UnsafeCampaignConfigError(CampaignResolutionError):
    """Raised when a matched or fallback campaign has unsafe or malformed configuration."""

    default_message = "Campaign configuration is unsafe under fail-closed policy."


__all__ = [
    "CampaignResolutionError",
    "DefaultCampaignMissingError",
    "UnsafeCampaignConfigError",
]
