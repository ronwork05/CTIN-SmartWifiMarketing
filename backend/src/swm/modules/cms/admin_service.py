"""CMS Admin Service: remote redirect immutable revisions & dual HTTPS allowlists (CP2-07).

Enforces:
- ``INV-2``: Zero-Trust HTTPS allowlists; rejects ``http://``, bare IP, wildcards, credentials,
  and strictly separates Auth Grant hosts from post-connect Landing redirect hosts.
- ``INV-4``: Audit logs record ``snapshot_ref`` and ``snapshot_confirmed`` cleanly with UTC time.
- ``INV-5``: Device-agnostic module with zero adapter-specific branching or imports.
"""

from __future__ import annotations

import ipaddress
import os
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from datetime import datetime
from typing import Any, Protocol
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import HttpUrl, TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from swm.core.auth_rbac import AdminPrincipal
from swm.core.errors import NotFoundError, ValidationError
from swm.core.time import ensure_utc, utc_now
from swm.db.enums import AuditOutcome, CampaignRevisionStatus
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
)
from swm.modules.cms.errors import UnsafeCampaignConfigError
from swm.modules.cms.resolver import validate_campaign_safety

_DEFAULT_REDIRECT_URL = "https://example.com/demo-landing"
_HOST_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_FORBIDDEN_HOST_CHARS = ("://", "*", "/", "?", "#", "@", ":")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_HTTP_URL_ADAPTER: TypeAdapter[HttpUrl] = TypeAdapter(HttpUrl)


class AuditWriter(Protocol):
    """Minimal protocol satisfied by ``swm.modules.analytics.audit.AuditLogger``."""

    async def log(
        self,
        *,
        actor_id: str,
        action: str,
        resource_type: str,
        outcome: AuditOutcome,
        tenant_id: UUID | None = None,
        resource_id: str | None = None,
        detail: Mapping[str, Any] | None = None,
        correlation_id: str | None = None,
        occurred_at: datetime | None = None,
    ) -> Any: ...


def validate_allowed_redirect_hosts(raw_hosts: Sequence[Any]) -> tuple[str, ...]:
    """Validate and normalize ``allowed_redirect_hosts`` to bare lowercase RFC-1123 FQDNs."""
    if isinstance(raw_hosts, str | bytes) or not isinstance(raw_hosts, Sequence):
        raise ValidationError("allowed_redirect_hosts must be a sequence of hostnames.")

    normalized: list[str] = []
    seen: set[str] = set()

    for item in raw_hosts:
        if not isinstance(item, str):
            raise ValidationError("Redirect host entry must be a string.")
        candidate = item.strip().lower()
        if not candidate:
            raise ValidationError("Redirect host entry must not be blank.")
        if any(ch.isspace() for ch in candidate) or _CONTROL_CHAR_RE.search(candidate):
            raise ValidationError("Redirect host entry must not contain whitespace.")
        if any(token in candidate for token in _FORBIDDEN_HOST_CHARS):
            raise ValidationError(
                "Redirect host entry must be a bare hostname without scheme, port, path, "
                "or wildcard."
            )
        if len(candidate) > 253:
            raise ValidationError("Redirect host entry exceeds maximum hostname length.")
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            pass
        else:
            raise ValidationError("Redirect host entry must be a domain name, not an IP address.")
        labels = candidate.split(".")
        if len(labels) < 2:
            raise ValidationError("Redirect host entry must be a fully-qualified domain name.")
        if any(not _HOST_LABEL_RE.fullmatch(label) for label in labels):
            raise ValidationError("Redirect host entry is not a valid RFC-1123 hostname.")
        if candidate not in seen:
            seen.add(candidate)
            normalized.append(candidate)

    if not normalized:
        raise ValidationError("allowed_redirect_hosts must not be empty.")

    return tuple(normalized)


def resolve_default_redirect_hosts(environ: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Resolve default tenant redirect allowlist from ``SWM_ALLOWED_REDIRECT_HOSTS`` or env."""
    source = os.environ if environ is None else environ
    raw_list = source.get("SWM_ALLOWED_REDIRECT_HOSTS", "").strip()
    if raw_list:
        return validate_allowed_redirect_hosts([item.strip() for item in raw_list.split(",")])

    raw_url = source.get("AP22_DEFAULT_REDIRECT_URL", _DEFAULT_REDIRECT_URL).strip()
    if not raw_url:
        raw_url = _DEFAULT_REDIRECT_URL
    parsed = urlsplit(raw_url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValidationError("Default redirect URL must use https:// with a valid hostname.")
    return validate_allowed_redirect_hosts([parsed.hostname])


def validate_redirect_after_connect_url(
    raw_url: str,
    *,
    allowed_redirect_hosts: Sequence[str],
    forbidden_grant_hosts: Sequence[str] = (),
) -> str:
    """Strictly validate ``redirect_after_connect`` against the landing allowlist (INV-2)."""
    if not isinstance(raw_url, str):
        raise ValidationError("redirect_after_connect must be a string URL.")
    candidate = raw_url.strip()
    if not candidate or _CONTROL_CHAR_RE.search(candidate):
        raise ValidationError("redirect_after_connect must not be empty or contain control chars.")
    if not candidate.lower().startswith("https://"):
        raise ValidationError("redirect_after_connect must start with https://.")
    if len(candidate) > 2048:
        raise ValidationError("redirect_after_connect exceeds maximum URL length.")

    parts = urlsplit(candidate)
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise ValidationError("redirect_after_connect must be a valid https:// URL.")
    if parts.username is not None or parts.password is not None:
        raise ValidationError("redirect_after_connect must not embed credentials.")

    host = parts.hostname.strip().lower()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValidationError("redirect_after_connect must use a domain name, not an IP address.")

    if len(host.split(".")) < 2:
        raise ValidationError("redirect_after_connect host must be a fully-qualified domain name.")

    try:
        _HTTP_URL_ADAPTER.validate_python(candidate)
    except PydanticValidationError as exc:
        raise ValidationError("redirect_after_connect URL is malformed.") from exc

    grant_set = {h.strip().lower() for h in forbidden_grant_hosts if h and h.strip()}
    if host in grant_set:
        raise ValidationError(
            f"Host '{host}' is reserved for Auth Grant (allowed_grant_hosts_json) and cannot "
            "be used as redirect_after_connect."
        )

    allowed_set = {h.strip().lower() for h in allowed_redirect_hosts if h and h.strip()}
    if host not in allowed_set:
        raise ValidationError(
            f"Redirect host '{host}' is not in tenant allowed_redirect_hosts allowlist."
        )

    return candidate


def _clean_snapshot_ref(raw: str | None) -> str | None:
    if raw is None:
        return None
    stripped = raw.strip()
    if not stripped:
        return None
    if len(stripped) > 128 or _CONTROL_CHAR_RE.search(stripped):
        raise ValidationError("Invalid snapshot_ref.")
    return stripped


def _to_revision_view(rev: CampaignRevisionRecordData) -> CampaignRevisionView:
    raw_redirect = rev.portal_flow_config.get("redirect_after_connect")
    raw_flow = rev.portal_flow_config.get("flow_type")
    return CampaignRevisionView(
        revision_id=rev.revision_id,
        campaign_id=rev.campaign_id,
        revision_no=rev.revision_no,
        status=rev.status,
        priority=rev.priority,
        activated_at=rev.activated_at,
        redirect_after_connect=raw_redirect if isinstance(raw_redirect, str) else None,
        flow_type=raw_flow if isinstance(raw_flow, str) else None,
        target_scope_json=deepcopy(rev.target_scope_json),
        created_at=rev.created_at,
    )


def _to_campaign_summary(
    camp: CampaignRecordData,
    active_rev: CampaignRevisionRecordData | None,
) -> CampaignSummaryView:
    raw_redirect = (
        active_rev.portal_flow_config.get("redirect_after_connect")
        if active_rev is not None
        else None
    )
    raw_flow = active_rev.portal_flow_config.get("flow_type") if active_rev is not None else None
    return CampaignSummaryView(
        campaign_id=camp.campaign_id,
        tenant_id=camp.tenant_id,
        name=camp.name,
        is_default=camp.is_default,
        status=camp.status,
        active_revision_id=camp.active_revision_id,
        active_revision_no=active_rev.revision_no if active_rev is not None else None,
        redirect_after_connect=raw_redirect if isinstance(raw_redirect, str) else None,
        flow_type=raw_flow if isinstance(raw_flow, str) else None,
        target_scope_json=deepcopy(active_rev.target_scope_json) if active_rev is not None else {},
        created_at=camp.created_at,
        updated_at=camp.updated_at,
        row_version=camp.row_version,
    )


class CmsAdminService:
    """Server-authoritative CMS service for remote redirects and dual allowlist governance."""

    def __init__(
        self,
        repository: CmsAdminRepository,
        *,
        default_redirect_hosts: Sequence[str] | None = None,
        audit_writer: AuditWriter | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._repository = repository
        self._default_redirect_hosts = (
            validate_allowed_redirect_hosts(default_redirect_hosts)
            if default_redirect_hosts is not None
            else resolve_default_redirect_hosts()
        )
        self._audit_writer = audit_writer
        self._clock = clock

    async def _write_audit(
        self,
        principal: AdminPrincipal,
        *,
        action: str,
        resource_type: str,
        resource_id: str,
        detail: Mapping[str, Any],
        correlation_id: str | None = None,
    ) -> None:
        if self._audit_writer is None:
            return
        await self._audit_writer.log(
            actor_id=str(principal.user_id),
            action=action,
            resource_type=resource_type,
            outcome=AuditOutcome.SUCCESS,
            tenant_id=principal.tenant_id,
            resource_id=resource_id,
            detail=detail,
            correlation_id=correlation_id,
            occurred_at=ensure_utc(self._clock()),
        )

    async def get_redirect_allowlist(self, principal: AdminPrincipal) -> RedirectAllowlistView:
        """Return effective post-connect landing allowlist for ``principal.tenant_id``."""
        override = await self._repository.get_latest_redirect_allowlist(principal.tenant_id)
        if override is not None:
            hosts, updated_at = override
            return RedirectAllowlistView(
                tenant_id=principal.tenant_id,
                allowed_redirect_hosts=list(hosts),
                source="tenant_override",
                updated_at=updated_at,
            )
        return RedirectAllowlistView(
            tenant_id=principal.tenant_id,
            allowed_redirect_hosts=list(self._default_redirect_hosts),
            source="env_default",
            updated_at=None,
        )

    async def list_effective_redirect_hosts_for_tenant(self, tenant_id: UUID) -> tuple[str, ...]:
        """Resolve effective tenant landing hosts for cross-allowlist separation checks."""
        override = await self._repository.get_latest_redirect_allowlist(tenant_id)
        if override is not None:
            return override[0]
        return self._default_redirect_hosts

    async def update_redirect_allowlist(
        self,
        principal: AdminPrincipal,
        *,
        allowed_redirect_hosts: Sequence[Any],
        snapshot_confirmed: bool = False,
        snapshot_ref: str | None = None,
        correlation_id: str | None = None,
    ) -> RedirectAllowlistView:
        """Update tenant post-connect landing allowlist (strictly disjoint from grant hosts)."""
        norm_hosts = validate_allowed_redirect_hosts(allowed_redirect_hosts)
        norm_snapshot_ref = _clean_snapshot_ref(snapshot_ref)

        grant_hosts = set(await self._repository.list_tenant_grant_hosts(principal.tenant_id))
        overlap = sorted(grant_hosts & set(norm_hosts))
        if overlap:
            raise ValidationError(
                f"Host(s) {overlap} belong to Auth Grant allowlists (allowed_grant_hosts_json) "
                "and cannot be added to allowed_redirect_hosts."
            )

        previous = await self.get_redirect_allowlist(principal)
        now_utc = ensure_utc(self._clock())

        if isinstance(self._repository, InMemoryCmsAdminRepository):
            self._repository.set_redirect_allowlist(principal.tenant_id, norm_hosts, now_utc)

        detail: dict[str, Any] = {
            "allowed_redirect_hosts": list(norm_hosts),
            "previous_hosts": list(previous.allowed_redirect_hosts),
            "snapshot_confirmed": bool(snapshot_confirmed),
        }
        if norm_snapshot_ref is not None:
            detail["snapshot_ref"] = norm_snapshot_ref

        await self._write_audit(
            principal,
            action=REDIRECT_ALLOWLIST_AUDIT_ACTION,
            resource_type="tenant_redirect_allowlist",
            resource_id=str(principal.tenant_id),
            detail=detail,
            correlation_id=correlation_id,
        )
        return RedirectAllowlistView(
            tenant_id=principal.tenant_id,
            allowed_redirect_hosts=list(norm_hosts),
            source="tenant_override",
            updated_at=now_utc,
        )

    async def list_campaigns(self, principal: AdminPrincipal) -> list[CampaignSummaryView]:
        """List all campaigns for ``principal.tenant_id`` with active revision metadata."""
        rows = await self._repository.list_campaigns_with_active_revision(principal.tenant_id)
        return [_to_campaign_summary(camp, rev) for camp, rev in rows]

    async def list_campaign_revisions(
        self, principal: AdminPrincipal, campaign_id: UUID
    ) -> list[CampaignRevisionView]:
        """List immutable revision history for a tenant-owned campaign."""
        existing = await self._repository.get_campaign_with_active_revision(
            principal.tenant_id, campaign_id
        )
        if existing is None:
            raise NotFoundError("Campaign not found.")
        revisions = await self._repository.list_campaign_revisions(principal.tenant_id, campaign_id)
        return [_to_revision_view(rev) for rev in revisions]

    async def publish_redirect_revision(
        self,
        principal: AdminPrincipal,
        campaign_id: UUID,
        *,
        row_version: int,
        redirect_after_connect: str,
        snapshot_confirmed: bool = False,
        snapshot_ref: str | None = None,
        correlation_id: str | None = None,
    ) -> RedirectRevisionResult:
        """Clone active revision, replace only ``redirect_after_connect``, and publish atomically.

        Prior revisions remain strictly immutable.
        """
        pair = await self._repository.get_campaign_with_active_revision(
            principal.tenant_id, campaign_id
        )
        if pair is None:
            raise NotFoundError("Campaign not found.")
        camp, active_rev = pair
        if active_rev is None:
            raise ValidationError("Campaign has no active revision to clone.")

        allowlist = await self.get_redirect_allowlist(principal)
        grant_hosts = await self._repository.list_tenant_grant_hosts(principal.tenant_id)
        validated_url = validate_redirect_after_connect_url(
            redirect_after_connect,
            allowed_redirect_hosts=allowlist.allowed_redirect_hosts,
            forbidden_grant_hosts=grant_hosts,
        )
        norm_snapshot_ref = _clean_snapshot_ref(snapshot_ref)

        cloned_flow = deepcopy(active_rev.portal_flow_config)
        previous_redirect = cloned_flow.get("redirect_after_connect")
        cloned_flow["redirect_after_connect"] = validated_url

        try:
            validate_campaign_safety(
                cloned_flow,
                active_rev.policy_config,
                allowed_redirect_hosts=allowlist.allowed_redirect_hosts,
            )
        except UnsafeCampaignConfigError as exc:
            raise ValidationError(str(exc)) from exc

        now_utc = ensure_utc(self._clock())
        candidate_rev = CampaignRevisionRecordData(
            revision_id=uuid.uuid4(),
            tenant_id=principal.tenant_id,
            campaign_id=campaign_id,
            revision_no=active_rev.revision_no + 1,
            portal_flow_config=cloned_flow,
            policy_config=deepcopy(active_rev.policy_config),
            schedule_config=deepcopy(active_rev.schedule_config),
            target_scope_json=deepcopy(active_rev.target_scope_json),
            priority=active_rev.priority,
            activated_at=now_utc,
            status=CampaignRevisionStatus.PUBLISHED,
            created_at=now_utc,
        )
        updated_camp, stored_rev = await self._repository.publish_redirect_revision(
            principal.tenant_id,
            campaign_id,
            expected_row_version=row_version,
            new_revision=candidate_rev,
            updated_at=now_utc,
        )

        detail: dict[str, Any] = {
            "campaign_name": camp.name,
            "previous_revision_id": str(active_rev.revision_id),
            "previous_revision_no": active_rev.revision_no,
            "new_revision_id": str(stored_rev.revision_id),
            "new_revision_no": stored_rev.revision_no,
            "previous_redirect_after_connect": (
                previous_redirect if isinstance(previous_redirect, str) else None
            ),
            "new_redirect_after_connect": validated_url,
            "previous_row_version": row_version,
            "new_row_version": updated_camp.row_version,
            "snapshot_confirmed": bool(snapshot_confirmed),
        }
        if norm_snapshot_ref is not None:
            detail["snapshot_ref"] = norm_snapshot_ref

        await self._write_audit(
            principal,
            action="cms.campaign.redirect_revision",
            resource_type="campaign",
            resource_id=str(campaign_id),
            detail=detail,
            correlation_id=correlation_id,
        )

        return RedirectRevisionResult(
            campaign=_to_campaign_summary(updated_camp, stored_rev),
            revision=_to_revision_view(stored_rev),
            previous_revision_id=active_rev.revision_id,
            previous_revision_no=active_rev.revision_no,
        )


__all__ = [
    "CmsAdminService",
    "resolve_default_redirect_hosts",
    "validate_allowed_redirect_hosts",
    "validate_redirect_after_connect_url",
]
