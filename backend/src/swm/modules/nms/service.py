"""NMS ApRegistry service: server-authoritative AP/Location/Tenant binding (INV-2, INV-5)."""

from __future__ import annotations

import hmac
import ipaddress
import logging
import re
import uuid
from collections.abc import Sequence
from typing import Any

from swm.adapters.base import EntryContext
from swm.core.errors import FailClosedError, SwmError
from swm.db.enums import ApStatus, LocationStatus, TenantStatus
from swm.modules.nms.errors import (
    AmbiguousApBindingError,
    ApBindingInactiveError,
    ApBindingNotFoundError,
    ApBindingSpoofError,
    UnsafeApConfigurationError,
)
from swm.modules.nms.models import LocationRecord, ResolvedApContext
from swm.modules.nms.repository import ApRepository

logger = logging.getLogger("swm.modules.nms")

_VENDOR_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_HOST_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_FORBIDDEN_HOST_CHARS = ("://", "*", "/", "?", "#", "@", ":")
_UNTRUSTED_AUTHORITY_KEYS = frozenset(
    {
        "tenant_id",
        "location_id",
        "allowed_grant_hosts",
        "allowed_grant_hosts_json",
        "ap_id",
    }
)
_MAX_LOCATION_DEPTH = 32


def validate_allowed_grant_hosts(raw_hosts: Sequence[Any]) -> tuple[str, ...]:
    """Validate and normalize ``allowed_grant_hosts_json`` to bare lowercase RFC-1123 hostnames."""
    if isinstance(raw_hosts, str | bytes) or not isinstance(raw_hosts, Sequence):
        raise UnsafeApConfigurationError(
            "allowed_grant_hosts_json must be a sequence of hostnames."
        )

    normalized: list[str] = []
    seen: set[str] = set()

    for item in raw_hosts:
        if not isinstance(item, str):
            raise UnsafeApConfigurationError("Grant host entry must be a string.")
        candidate = item.strip().lower()
        if not candidate:
            raise UnsafeApConfigurationError("Grant host entry must not be blank.")
        if any(ch.isspace() for ch in candidate):
            raise UnsafeApConfigurationError("Grant host entry must not contain whitespace.")
        if any(token in candidate for token in _FORBIDDEN_HOST_CHARS):
            raise UnsafeApConfigurationError(
                "Grant host entry must be a bare hostname without scheme, port, path, or wildcard."
            )
        if len(candidate) > 253:
            raise UnsafeApConfigurationError("Grant host entry exceeds maximum hostname length.")
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            pass
        else:
            raise UnsafeApConfigurationError(
                "Grant host entry must be a domain name, not an IP address."
            )
        labels = candidate.split(".")
        if len(labels) < 2:
            raise UnsafeApConfigurationError(
                "Grant host entry must be a fully-qualified domain name."
            )
        if any(not _HOST_LABEL_RE.fullmatch(label) for label in labels):
            raise UnsafeApConfigurationError("Grant host entry is not a valid RFC-1123 hostname.")
        if candidate not in seen:
            seen.add(candidate)
            normalized.append(candidate)

    if not normalized:
        raise UnsafeApConfigurationError("allowed_grant_hosts_json must not be empty.")

    return tuple(normalized)


def _resolve_location_chain(
    leaf: LocationRecord,
    ancestors: Sequence[LocationRecord],
    tenant_id: uuid.UUID,
    tenant_timezone: str,
) -> tuple[tuple[uuid.UUID, ...], str]:
    """Build root->leaf location_path and effective timezone, failing closed on bad trees."""
    by_id: dict[uuid.UUID, LocationRecord] = {leaf.location_id: leaf}
    for loc in ancestors:
        if loc.tenant_id != tenant_id:
            raise ApBindingSpoofError("Location ancestor belongs to a different tenant.")
        by_id[loc.location_id] = loc

    leaf_to_root: list[LocationRecord] = []
    visited: set[uuid.UUID] = set()
    current_id: uuid.UUID | None = leaf.location_id

    while current_id is not None:
        if current_id in visited:
            raise UnsafeApConfigurationError("Cyclic location hierarchy detected.")
        if len(leaf_to_root) >= _MAX_LOCATION_DEPTH:
            raise UnsafeApConfigurationError("Location hierarchy exceeds maximum depth.")
        visited.add(current_id)

        node = by_id.get(current_id)
        if node is None:
            raise UnsafeApConfigurationError("Location parent reference is missing.")
        if node.tenant_id != tenant_id:
            raise ApBindingSpoofError("Location ancestor belongs to a different tenant.")
        if node.status != LocationStatus.ACTIVE:
            raise ApBindingInactiveError("Location ancestor is not active.")

        leaf_to_root.append(node)
        current_id = node.parent_id

    effective_tz = next(
        (node.timezone.strip() for node in leaf_to_root if node.timezone and node.timezone.strip()),
        tenant_timezone.strip() if tenant_timezone else "",
    )
    if not effective_tz:
        raise UnsafeApConfigurationError("Effective timezone is missing for location/tenant.")

    root_to_leaf = tuple(node.location_id for node in reversed(leaf_to_root))
    return root_to_leaf, effective_tz


class ApRegistry:
    """Server-authoritative AP binding resolver (INV-2, INV-5)."""

    def __init__(self, repository: ApRepository) -> None:
        self._repository = repository

    async def get_by_binding(
        self,
        *,
        vendor_code: str,
        ap_identifier: str,
        ssid: str | None = None,
        ap_mac_hash: str | None = None,
        require_ssid: bool = False,
    ) -> ResolvedApContext:
        """Resolve server-side AP, Location, Tenant, and allowlist from AP binding only.

        Intentionally does NOT accept ``tenant_id`` or ``location_id`` parameters (INV-2).
        """
        norm_vendor = (vendor_code or "").strip().lower()
        norm_ap_id = (ap_identifier or "").strip()
        if not _VENDOR_CODE_RE.fullmatch(norm_vendor) or not norm_ap_id:
            raise ApBindingNotFoundError("Invalid access point binding identifier.")

        try:
            matches = await self._repository.find_by_vendor_and_identifier(norm_vendor, norm_ap_id)
        except SwmError:
            raise
        except Exception as exc:
            raise FailClosedError("Failed to query access point binding.") from exc

        if not matches:
            raise ApBindingNotFoundError()
        if len(matches) > 1:
            raise AmbiguousApBindingError()

        bundle = matches[0]
        tenant = bundle.tenant
        location = bundle.location
        ap = bundle.access_point

        if tenant.tenant_id != ap.tenant_id or location.tenant_id != ap.tenant_id:
            raise ApBindingSpoofError("Cross-tenant AP/Location binding mismatch.")
        if location.location_id != ap.location_id:
            raise ApBindingSpoofError("Access point location binding mismatch.")

        if tenant.status != TenantStatus.ACTIVE:
            raise ApBindingInactiveError("Tenant is not active.")
        if location.status != LocationStatus.ACTIVE:
            raise ApBindingInactiveError("Location is not active.")
        if ap.status != ApStatus.ACTIVE:
            raise ApBindingInactiveError("Access point is not active.")

        if ap_mac_hash is not None:
            candidate_hash = ap_mac_hash.strip()
            if not candidate_hash or not ap.ap_mac_hash:
                raise ApBindingSpoofError("Access point MAC hash verification failed.")
            if not hmac.compare_digest(ap.ap_mac_hash, candidate_hash):
                raise ApBindingSpoofError("Access point MAC hash mismatch.")

        resolved_ssid: str | None = None
        if ssid is None:
            if require_ssid:
                raise ApBindingSpoofError("SSID is required for this access point binding.")
        else:
            stripped_ssid = ssid.strip()
            if not stripped_ssid:
                raise ApBindingSpoofError("SSID must not be blank.")
            if ap.ssid_map and stripped_ssid not in ap.ssid_map:
                raise ApBindingSpoofError("SSID is not authorized for this access point.")
            resolved_ssid = stripped_ssid

        ancestors: Sequence[LocationRecord] = ()
        if location.parent_id is not None:
            try:
                ancestors = await self._repository.get_location_ancestors(
                    ap.tenant_id, ap.location_id
                )
            except SwmError:
                raise
            except Exception as exc:
                raise FailClosedError("Failed to resolve location hierarchy.") from exc

        location_path, effective_tz = _resolve_location_chain(
            location, ancestors, ap.tenant_id, tenant.timezone
        )
        allowed_hosts = validate_allowed_grant_hosts(ap.allowed_grant_hosts_json)
        ssid_map = {str(k): str(v) for k, v in ap.ssid_map.items()}

        return ResolvedApContext(
            tenant_id=tenant.tenant_id,
            tenant_code=tenant.tenant_code,
            tenant_timezone=tenant.timezone,
            tenant_locale=tenant.locale,
            location_id=location.location_id,
            location_code=location.location_code,
            location_type=location.type,
            location_timezone=effective_tz,
            location_path=location_path,
            ap_id=ap.ap_id,
            ap_identifier=ap.ap_identifier,
            vendor_code=ap.vendor_code.strip().lower(),
            allowed_grant_hosts=allowed_hosts,
            ssid_map=ssid_map,
            resolved_ssid=resolved_ssid,
            ap_groups=ap.ap_groups,
            capability_profile=dict(ap.capability_profile_json),
            mac_hash_key_ref=tenant.mac_hash_key_ref,
            adapter_version=ap.adapter_version,
        )

    async def get_by_entry_context(
        self,
        entry: EntryContext,
        *,
        ap_mac_hash: str | None = None,
        require_ssid: bool = False,
    ) -> ResolvedApContext:
        """Resolve server-authoritative AP context from a parsed EntryContext.

        Any authority fields (e.g. ``tenant_id``, ``location_id``, ``allowed_grant_hosts``)
        present in ``entry.vendor_context`` are ignored and logged (INV-2, INV-4).
        """
        untrusted_keys = sorted(
            k for k in entry.vendor_context if k.strip().lower() in _UNTRUSTED_AUTHORITY_KEYS
        )
        if untrusted_keys:
            logger.warning(
                "Ignored untrusted authority keys in vendor_context.",
                extra={
                    "ap_identifier": entry.ap_identifier,
                    "ignored_keys": untrusted_keys,
                },
            )

        return await self.get_by_binding(
            vendor_code=entry.vendor_code,
            ap_identifier=entry.ap_identifier,
            ssid=entry.ssid,
            ap_mac_hash=ap_mac_hash,
            require_ssid=require_ssid,
        )


__all__ = [
    "ApRegistry",
    "validate_allowed_grant_hosts",
]
