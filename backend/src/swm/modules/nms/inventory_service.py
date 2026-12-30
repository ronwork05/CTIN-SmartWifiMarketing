"""NMS soft CRUD inventory, capability matrix, and RADIUS observation service (CP2-04).

Enforces:
- ``INV-1``: Control/Data separation (``PENDING`` != ``ACTIVE``; ``STALE`` never infers ``ENDED``).
- ``INV-2``: Server-authoritative ``tenant_id`` and ``location_scope``; https-only grant allowlist.
- ``INV-3``: Truthful capability matrix (AP telemetry ``UNKNOWN`` => ``health_state=UNKNOWN``).
- ``INV-4``: In-memory MAC hashing, masked hash output, zero raw secrets/MACs in logs/audits.
- ``INV-5``: Zero concrete adapter imports or vendor-name branching (``AdapterRegistry`` only).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from swm.adapters.base import (
    TIER1_CAPABILITY_KEYS,
    TIER2_CAPABILITY_KEYS,
    AdapterCapabilityMatrix,
    CapabilityState,
    GrantMethod,
)
from swm.adapters.errors import AdapterNotFoundError, MockAdapterDisallowedError
from swm.adapters.registry import AdapterRegistry
from swm.core.auth_rbac import AdminPrincipal
from swm.core.crypto import contains_raw_mac, hash_mac
from swm.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from swm.core.time import ensure_utc, utc_now
from swm.db.enums import (
    ApHealthState,
    ApStatus,
    AuditOutcome,
    LocationStatus,
    LocationType,
    SessionLifecycleState,
    SessionObservationState,
)
from swm.modules.nms.config import NmsConfig
from swm.modules.nms.errors import UnsafeApConfigurationError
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
    VendorCatalogEntry,
    classify_nms_session_observation,
    mask_mac_hash,
)
from swm.modules.nms.inventory_repository import NmsInventoryRepository
from swm.modules.nms.service import validate_allowed_grant_hosts

_LOCATION_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_MAX_SSID_MAP_ENTRIES = 32
_MAX_SSID_KEY_LEN = 64
_MAX_SSID_VALUE_LEN = 128
_MAX_LOCATION_DEPTH = 32
_MAX_SESSIONS_LIMIT = 200
_RUNBOOK_REQUIRED_OPS: tuple[str, ...] = (
    "discover",
    "provision",
    "readback",
    "disconnect_session",
    "apply_policy",
)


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


def _validate_clean_text(
    raw: str,
    field_name: str,
    *,
    min_len: int = 1,
    max_len: int,
    forbid_raw_mac: bool = False,
) -> str:
    stripped = raw.strip()
    if len(stripped) < min_len or len(stripped) > max_len or _CONTROL_CHAR_RE.search(stripped):
        raise ValidationError(f"Invalid {field_name}.")
    if forbid_raw_mac and contains_raw_mac(stripped):
        raise ValidationError(f"{field_name} must not contain a raw MAC address.")
    return stripped


def _validate_optional_clean_text(
    raw: str | None,
    field_name: str,
    *,
    max_len: int,
    forbid_raw_mac: bool = False,
) -> str | None:
    if raw is None:
        return None
    stripped = raw.strip()
    if not stripped:
        return None
    if len(stripped) > max_len or _CONTROL_CHAR_RE.search(stripped):
        raise ValidationError(f"Invalid {field_name}.")
    if forbid_raw_mac and contains_raw_mac(stripped):
        raise ValidationError(f"{field_name} must not contain a raw MAC address.")
    return stripped


def _validate_location_code(raw: str) -> str:
    code = raw.strip()
    if not _LOCATION_CODE_RE.fullmatch(code):
        raise ValidationError(
            "location_code must be 1..64 alphanumeric characters with '.', '_', or '-'."
        )
    return code


def _validate_optional_timezone(raw: str | None) -> str | None:
    if raw is None:
        return None
    tz = raw.strip()
    if not tz:
        return None
    if len(tz) > 64 or _CONTROL_CHAR_RE.search(tz):
        raise ValidationError("Invalid timezone identifier.")
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationError(f"Unknown IANA timezone '{tz}'.") from exc
    return tz


def _validate_geo_pair(
    geo_lat: Decimal | None,
    geo_lng: Decimal | None,
) -> tuple[Decimal | None, Decimal | None]:
    if geo_lat is not None and (geo_lat < Decimal("-90") or geo_lat > Decimal("90")):
        raise ValidationError("geo_lat must be between -90 and 90.")
    if geo_lng is not None and (geo_lng < Decimal("-180") or geo_lng > Decimal("180")):
        raise ValidationError("geo_lng must be between -180 and 180.")
    return geo_lat, geo_lng


def _validate_ssid_map(raw_map: Mapping[str, Any]) -> dict[str, str]:
    if len(raw_map) > _MAX_SSID_MAP_ENTRIES:
        raise ValidationError(f"ssid_map exceeds maximum of {_MAX_SSID_MAP_ENTRIES} entries.")
    normalized: dict[str, str] = {}
    for raw_key, raw_val in raw_map.items():
        if not isinstance(raw_key, str) or not isinstance(raw_val, str):
            raise ValidationError("ssid_map keys and values must be strings.")
        key = _validate_clean_text(
            raw_key,
            "ssid_map key",
            max_len=_MAX_SSID_KEY_LEN,
            forbid_raw_mac=True,
        )
        val = _validate_clean_text(
            raw_val,
            "ssid_map value",
            max_len=_MAX_SSID_VALUE_LEN,
            forbid_raw_mac=True,
        )
        normalized[key] = val
    return normalized


def _parse_capability_overrides(raw_section: Any) -> dict[str, CapabilityState]:
    if not isinstance(raw_section, Mapping):
        return {}
    parsed: dict[str, CapabilityState] = {}
    for key, raw_state in raw_section.items():
        if not isinstance(key, str) or not isinstance(raw_state, str):
            continue
        try:
            parsed[key] = CapabilityState(raw_state.strip().upper())
        except ValueError:
            parsed[key] = CapabilityState.UNKNOWN
    return parsed


def _tier2_enabled_and_runbook(
    tier2: Mapping[str, CapabilityState],
) -> tuple[dict[str, bool], bool]:
    enabled = {key: state == CapabilityState.SUPPORTED for key, state in tier2.items()}
    manual_required = any(not enabled.get(op, False) for op in _RUNBOOK_REQUIRED_OPS)
    return enabled, manual_required


def _build_ancestor_ids(
    location_id: UUID,
    by_id: Mapping[UUID, LocationEntity],
) -> tuple[UUID, ...]:
    ancestors: list[UUID] = []
    visited: set[UUID] = {location_id}
    node = by_id.get(location_id)
    current_parent = node.parent_id if node is not None else None
    while current_parent is not None:
        if current_parent in visited or len(ancestors) >= _MAX_LOCATION_DEPTH:
            raise ConflictError("Cyclic or over-deep location hierarchy detected.")
        visited.add(current_parent)
        parent = by_id.get(current_parent)
        if parent is None:
            break
        ancestors.append(parent.location_id)
        current_parent = parent.parent_id
    return tuple(ancestors)


def _build_descendant_ids(
    root_id: UUID,
    by_parent: Mapping[UUID | None, Sequence[LocationEntity]],
) -> set[UUID]:
    collected: set[UUID] = set()
    stack: list[UUID] = [root_id]
    while stack:
        current = stack.pop()
        if current in collected:
            continue
        collected.add(current)
        for child in by_parent.get(current, ()):
            if child.location_id not in collected:
                stack.append(child.location_id)
    return collected


def _build_location_tree(items: Sequence[LocationEntity]) -> list[LocationTreeNode]:
    if not items:
        return []
    visible_ids = {item.location_id for item in items}
    children_by_parent: dict[UUID | None, list[LocationEntity]] = {}
    for item in items:
        effective_parent = item.parent_id if item.parent_id in visible_ids else None
        children_by_parent.setdefault(effective_parent, []).append(item)

    for siblings in children_by_parent.values():
        siblings.sort(key=lambda loc: (LOCATION_TYPE_RANK[loc.type], loc.location_code))

    def _materialize(loc: LocationEntity) -> LocationTreeNode:
        return LocationTreeNode(
            location_id=loc.location_id,
            tenant_id=loc.tenant_id,
            parent_id=loc.parent_id,
            location_code=loc.location_code,
            name=loc.name,
            type=loc.type,
            address=loc.address,
            city_code=loc.city_code,
            region_code=loc.region_code,
            geo_lat=loc.geo_lat,
            geo_lng=loc.geo_lng,
            timezone=loc.timezone,
            status=loc.status,
            created_at=loc.created_at,
            updated_at=loc.updated_at,
            row_version=loc.row_version,
            children=[_materialize(child) for child in children_by_parent.get(loc.location_id, ())],
        )

    return [_materialize(root) for root in children_by_parent.get(None, ())]


def _matrix_from_adapter(matrix: AdapterCapabilityMatrix) -> CapabilityMatrixView:
    enabled, manual_required = _tier2_enabled_and_runbook(matrix.tier2)
    return CapabilityMatrixView(
        vendor_code=matrix.vendor_code,
        adapter_version=matrix.adapter_version,
        tier1=dict(matrix.tier1),
        tier2=dict(matrix.tier2),
        grant_methods=list(matrix.grant_methods),
        tier2_actions_enabled=enabled,
        manual_runbook_required=manual_required,
        runbook_ref=RUNBOOK_TIER2_REF,
        notes=matrix.notes,
    )


def _matrix_from_stored_profile(ap: AccessPointEntity) -> CapabilityMatrixView:
    profile = ap.capability_profile_json
    raw_t1 = _parse_capability_overrides(profile.get("tier1"))
    raw_t2 = _parse_capability_overrides(profile.get("tier2"))
    tier1 = {k: raw_t1.get(k, CapabilityState.UNKNOWN) for k in TIER1_CAPABILITY_KEYS}
    tier2 = {k: raw_t2.get(k, CapabilityState.UNKNOWN) for k in TIER2_CAPABILITY_KEYS}
    raw_methods = profile.get("grant_methods")
    grant_methods: list[GrantMethod] = []
    if isinstance(raw_methods, list | tuple):
        for item in raw_methods:
            if isinstance(item, str):
                try:
                    grant_methods.append(GrantMethod(item.strip().upper()))
                except ValueError:
                    continue
    enabled, manual_required = _tier2_enabled_and_runbook(tier2)
    raw_notes = profile.get("notes")
    return CapabilityMatrixView(
        vendor_code=ap.vendor_code,
        adapter_version=ap.adapter_version or str(profile.get("adapter_version") or "unknown"),
        tier1=tier1,
        tier2=tier2,
        grant_methods=grant_methods,
        tier2_actions_enabled=enabled,
        manual_runbook_required=manual_required,
        runbook_ref=RUNBOOK_TIER2_REF,
        notes=raw_notes if isinstance(raw_notes, str) else "",
    )


class NmsInventoryService:
    """Server-authoritative soft CRUD NMS service (CP2-04, INV-1..5)."""

    def __init__(
        self,
        repository: NmsInventoryRepository,
        adapter_registry: AdapterRegistry,
        *,
        mac_hash_pepper: str,
        mac_hash_key_version: str = "v1",
        nms_config: NmsConfig | None = None,
        audit_writer: AuditWriter | None = None,
        redirect_hosts_provider: Callable[[UUID], Awaitable[Sequence[str]]] | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._repository = repository
        self._adapter_registry = adapter_registry
        self._mac_hash_pepper = mac_hash_pepper
        self._mac_hash_key_version = mac_hash_key_version
        self._nms_config = nms_config or NmsConfig()
        self._audit_writer = audit_writer
        self._redirect_hosts_provider = redirect_hosts_provider
        self._clock = clock

    async def _assert_grant_hosts_disjoint(
        self, tenant_id: UUID, grant_hosts: Sequence[str]
    ) -> None:
        if self._redirect_hosts_provider is None:
            return
        raw_redirect_hosts = await self._redirect_hosts_provider(tenant_id)
        redirect_set = {h.strip().lower() for h in raw_redirect_hosts if h and h.strip()}
        overlap = sorted(redirect_set & {h.strip().lower() for h in grant_hosts if h and h.strip()})
        if overlap:
            raise ValidationError(
                f"Grant host(s) {overlap} belong to the post-connect redirect allowlist "
                "and cannot be added to allowed_grant_hosts_json."
            )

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

    def _build_capability_matrix(self, ap: AccessPointEntity) -> CapabilityMatrixView:
        if self._adapter_registry.has(ap.vendor_code):
            catalog = self._adapter_registry.get(ap.vendor_code).capabilities()
            profile = ap.capability_profile_json
            overrides: dict[str, CapabilityState] = {}
            overrides.update(_parse_capability_overrides(profile.get("tier1")))
            overrides.update(_parse_capability_overrides(profile.get("tier2")))
            effective = catalog.effective_with(binding_overrides=overrides or None)
            return _matrix_from_adapter(effective)
        return _matrix_from_stored_profile(ap)

    def _build_ap_view(self, ap: AccessPointEntity) -> AccessPointView:
        matrix = self._build_capability_matrix(ap)
        telemetry_state = matrix.tier2.get("fetch_telemetry", CapabilityState.UNKNOWN)
        # INV-3: Never claim a healthy/degraded/offline AP state without SUPPORTED telemetry.
        effective_health = (
            ap.health_state
            if telemetry_state == CapabilityState.SUPPORTED
            else ApHealthState.UNKNOWN
        )
        return AccessPointView(
            ap_id=ap.ap_id,
            tenant_id=ap.tenant_id,
            location_id=ap.location_id,
            vendor_code=ap.vendor_code,
            model_code=ap.model_code,
            ap_identifier=ap.ap_identifier,
            ap_mac_hash_masked=mask_mac_hash(ap.ap_mac_hash),
            has_ap_mac_hash=bool(ap.ap_mac_hash),
            ssid_map=dict(ap.ssid_map),
            allowed_grant_hosts_json=list(ap.allowed_grant_hosts_json),
            adapter_version=ap.adapter_version,
            health_state=effective_health,
            telemetry_capability_state=telemetry_state,
            last_observed_at=ap.last_observed_at,
            status=ap.status,
            capability_matrix=matrix,
            capability_profile_json=dict(ap.capability_profile_json),
            created_at=ap.created_at,
            updated_at=ap.updated_at,
            row_version=ap.row_version,
        )

    def _resolve_adapter_capabilities(self, raw_adapter_code: str) -> AdapterCapabilityMatrix:
        normalized_code = raw_adapter_code.strip().lower()
        if not normalized_code:
            raise ValidationError("vendor_code must not be blank.")
        try:
            adapter = self._adapter_registry.get(normalized_code)
        except (AdapterNotFoundError, MockAdapterDisallowedError) as exc:
            raise ValidationError("Unsupported or disallowed vendor_code.") from exc
        return adapter.capabilities()

    def _resolve_ap_mac_hash(
        self,
        *,
        ap_mac: str | None,
        ap_mac_hash: str | None,
    ) -> str | None:
        if ap_mac is not None and ap_mac_hash is not None:
            raise ValidationError("Provide either ap_mac or ap_mac_hash, not both.")
        if ap_mac is not None:
            stripped = ap_mac.strip()
            if not stripped:
                return None
            try:
                return hash_mac(
                    stripped,
                    self._mac_hash_pepper,
                    key_version=self._mac_hash_key_version,
                )
            except ValueError as exc:
                raise ValidationError("Invalid AP MAC address format.") from exc
        if ap_mac_hash is not None:
            stripped_hash = ap_mac_hash.strip()
            if not stripped_hash:
                return None
            if len(stripped_hash) > 160 or _CONTROL_CHAR_RE.search(stripped_hash):
                raise ValidationError("Invalid ap_mac_hash.")
            if contains_raw_mac(stripped_hash):
                raise ValidationError("ap_mac_hash must not contain a raw MAC address.")
            return stripped_hash
        return None

    async def _load_locations_map(self, tenant_id: UUID) -> dict[UUID, LocationEntity]:
        rows = await self._repository.list_locations(tenant_id)
        return {row.location_id: row for row in rows}

    # --- Vendor catalog ---

    def list_vendors(self) -> list[VendorCatalogEntry]:
        """List registered adapter capability entries exclusively from ``AdapterRegistry``."""
        catalog = self._adapter_registry.list_capabilities()
        entries: list[VendorCatalogEntry] = []
        for matrix in catalog.values():
            enabled, manual_required = _tier2_enabled_and_runbook(matrix.tier2)
            entries.append(
                VendorCatalogEntry(
                    vendor_code=matrix.vendor_code,
                    adapter_version=matrix.adapter_version,
                    tier1=dict(matrix.tier1),
                    tier2=dict(matrix.tier2),
                    grant_methods=list(matrix.grant_methods),
                    tier2_actions_enabled=enabled,
                    manual_runbook_required=manual_required,
                    runbook_ref=RUNBOOK_TIER2_REF,
                    notes=matrix.notes,
                )
            )
        return entries

    # --- Locations soft CRUD ---

    async def list_locations(
        self,
        principal: AdminPrincipal,
        *,
        status: LocationStatus | None = None,
        location_type: LocationType | None = None,
        include_archived: bool = True,
    ) -> LocationListResult:
        """List locations scoped to ``principal.tenant_id`` and ``principal.location_scope``."""
        by_id = await self._load_locations_map(principal.tenant_id)
        scoped: list[LocationEntity] = []
        for loc in by_id.values():
            ancestors = _build_ancestor_ids(loc.location_id, by_id)
            if not principal.location_scope.allows_location(
                loc.location_id, ancestor_ids=ancestors
            ):
                continue
            if status is not None and loc.status != status:
                continue
            if status is None and not include_archived and loc.status == LocationStatus.ARCHIVED:
                continue
            if location_type is not None and loc.type != location_type:
                continue
            scoped.append(loc)

        scoped.sort(key=lambda item: (LOCATION_TYPE_RANK[item.type], item.location_code))
        return LocationListResult(
            items=scoped,
            tree=_build_location_tree(scoped),
            total=len(scoped),
        )

    async def get_location(self, principal: AdminPrincipal, location_id: UUID) -> LocationEntity:
        """Fetch one location enforcing tenant isolation (404) and location scope (403)."""
        by_id = await self._load_locations_map(principal.tenant_id)
        loc = by_id.get(location_id)
        if loc is None:
            raise NotFoundError("Location not found.")
        ancestors = _build_ancestor_ids(location_id, by_id)
        principal.assert_location_access(location_id, ancestor_ids=ancestors)
        return loc

    async def create_location(
        self,
        principal: AdminPrincipal,
        *,
        parent_id: UUID | None,
        location_code: str,
        name: str,
        location_type: LocationType,
        address: str | None = None,
        city_code: str | None = None,
        region_code: str | None = None,
        geo_lat: Decimal | None = None,
        geo_lng: Decimal | None = None,
        timezone: str | None = None,
        status: LocationStatus = LocationStatus.ACTIVE,
        snapshot_ref: str | None = None,
        correlation_id: str | None = None,
    ) -> LocationEntity:
        """Create a new location node enforcing hierarchy rank, scope, and tenant isolation."""
        if status == LocationStatus.ARCHIVED:
            raise ValidationError("Cannot create a location directly in ARCHIVED status.")

        norm_code = _validate_location_code(location_code)
        norm_name = _validate_clean_text(name, "name", max_len=200)
        norm_address = _validate_optional_clean_text(address, "address", max_len=500)
        norm_city = _validate_optional_clean_text(city_code, "city_code", max_len=32)
        norm_region = _validate_optional_clean_text(region_code, "region_code", max_len=32)
        norm_tz = _validate_optional_timezone(timezone)
        norm_lat, norm_lng = _validate_geo_pair(geo_lat, geo_lng)
        norm_snapshot_ref = _validate_optional_clean_text(snapshot_ref, "snapshot_ref", max_len=128)

        by_id = await self._load_locations_map(principal.tenant_id)
        if parent_id is None:
            if not principal.location_scope.all:
                raise ForbiddenError("Root location creation requires full tenant location scope.")
        else:
            parent = by_id.get(parent_id)
            if parent is None:
                raise ValidationError("Parent location does not exist in this tenant.")
            parent_ancestors = _build_ancestor_ids(parent_id, by_id)
            principal.assert_location_access(parent_id, ancestor_ids=parent_ancestors)
            if parent.status == LocationStatus.ARCHIVED:
                raise ValidationError("Cannot attach a location under an ARCHIVED parent.")
            if LOCATION_TYPE_RANK[parent.type] >= LOCATION_TYPE_RANK[location_type]:
                raise ValidationError(
                    "Invalid location hierarchy: parent must be strictly higher than child "
                    "(SITE -> BUILDING -> FLOOR -> ZONE)."
                )

        now_utc = ensure_utc(self._clock())
        entity = LocationEntity(
            location_id=uuid.uuid4(),
            tenant_id=principal.tenant_id,
            parent_id=parent_id,
            location_code=norm_code,
            name=norm_name,
            type=location_type,
            address=norm_address,
            city_code=norm_city,
            region_code=norm_region,
            geo_lat=norm_lat,
            geo_lng=norm_lng,
            timezone=norm_tz,
            status=status,
            created_at=now_utc,
            updated_at=now_utc,
            row_version=1,
        )
        stored = await self._repository.create_location(entity)

        detail: dict[str, Any] = {
            "location_code": stored.location_code,
            "type": stored.type.value,
            "status": stored.status.value,
            "parent_id": str(stored.parent_id) if stored.parent_id is not None else None,
            "row_version": stored.row_version,
        }
        if norm_snapshot_ref is not None:
            detail["snapshot_ref"] = norm_snapshot_ref

        await self._write_audit(
            principal,
            action="nms.location.create",
            resource_type="location",
            resource_id=str(stored.location_id),
            detail=detail,
            correlation_id=correlation_id,
        )
        return stored

    async def update_location(
        self,
        principal: AdminPrincipal,
        location_id: UUID,
        *,
        row_version: int,
        fields_set: frozenset[str],
        parent_id: UUID | None = None,
        location_code: str | None = None,
        name: str | None = None,
        location_type: LocationType | None = None,
        address: str | None = None,
        city_code: str | None = None,
        region_code: str | None = None,
        geo_lat: Decimal | None = None,
        geo_lng: Decimal | None = None,
        timezone: str | None = None,
        status: LocationStatus | None = None,
        snapshot_ref: str | None = None,
        correlation_id: str | None = None,
    ) -> LocationEntity:
        """Update or archive a location with optimistic locking (``row_version`` -> 409)."""
        by_id = await self._load_locations_map(principal.tenant_id)
        current = by_id.get(location_id)
        if current is None:
            raise NotFoundError("Location not found.")
        current_ancestors = _build_ancestor_ids(location_id, by_id)
        principal.assert_location_access(location_id, ancestor_ids=current_ancestors)

        norm_snapshot_ref = _validate_optional_clean_text(snapshot_ref, "snapshot_ref", max_len=128)

        target_parent_id = current.parent_id
        target_type = current.type
        values: dict[str, Any] = {}

        if "location_code" in fields_set:
            if location_code is None:
                raise ValidationError("location_code cannot be null.")
            values["location_code"] = _validate_location_code(location_code)

        if "name" in fields_set:
            if name is None:
                raise ValidationError("name cannot be null.")
            values["name"] = _validate_clean_text(name, "name", max_len=200)

        if "type" in fields_set:
            if location_type is None:
                raise ValidationError("type cannot be null.")
            target_type = location_type
            values["type"] = location_type.value

        if "address" in fields_set:
            values["address"] = _validate_optional_clean_text(address, "address", max_len=500)
        if "city_code" in fields_set:
            values["city_code"] = _validate_optional_clean_text(city_code, "city_code", max_len=32)
        if "region_code" in fields_set:
            values["region_code"] = _validate_optional_clean_text(
                region_code, "region_code", max_len=32
            )
        if "timezone" in fields_set:
            values["timezone"] = _validate_optional_timezone(timezone)

        if "geo_lat" in fields_set or "geo_lng" in fields_set:
            new_lat = geo_lat if "geo_lat" in fields_set else current.geo_lat
            new_lng = geo_lng if "geo_lng" in fields_set else current.geo_lng
            norm_lat, norm_lng = _validate_geo_pair(new_lat, new_lng)
            if "geo_lat" in fields_set:
                values["geo_lat"] = norm_lat
            if "geo_lng" in fields_set:
                values["geo_lng"] = norm_lng

        if "parent_id" in fields_set:
            target_parent_id = parent_id
            if target_parent_id is None:
                if not principal.location_scope.all:
                    raise ForbiddenError(
                        "Detaching a location to root requires full tenant location scope."
                    )
            else:
                if target_parent_id == location_id:
                    raise ValidationError("Location cannot be its own parent.")
                new_parent = by_id.get(target_parent_id)
                if new_parent is None:
                    raise ValidationError("Parent location does not exist in this tenant.")
                new_parent_ancestors = _build_ancestor_ids(target_parent_id, by_id)
                if location_id in new_parent_ancestors:
                    raise ValidationError("Cyclic location hierarchy is forbidden.")
                principal.assert_location_access(
                    target_parent_id, ancestor_ids=new_parent_ancestors
                )
                if new_parent.status == LocationStatus.ARCHIVED:
                    raise ValidationError("Cannot move a location under an ARCHIVED parent.")
            values["parent_id"] = target_parent_id

        if "parent_id" in fields_set or "type" in fields_set:
            if target_parent_id is not None:
                parent_node = by_id.get(target_parent_id)
                if (
                    parent_node is not None
                    and LOCATION_TYPE_RANK[parent_node.type] >= LOCATION_TYPE_RANK[target_type]
                ):
                    raise ValidationError(
                        "Invalid location hierarchy: parent must be strictly higher than child "
                        "(SITE -> BUILDING -> FLOOR -> ZONE)."
                    )
            if "type" in fields_set:
                for child in by_id.values():
                    if child.parent_id == location_id and (
                        LOCATION_TYPE_RANK[target_type] >= LOCATION_TYPE_RANK[child.type]
                    ):
                        raise ValidationError(
                            "Cannot change location type to a rank equal or lower than its child."
                        )

        archiving = False
        if "status" in fields_set:
            if status is None:
                raise ValidationError("status cannot be null.")
            if status == LocationStatus.ARCHIVED and current.status != LocationStatus.ARCHIVED:
                (
                    active_children,
                    active_aps,
                ) = await self._repository.count_active_location_dependents(
                    principal.tenant_id, location_id
                )
                if active_children > 0 or active_aps > 0:
                    raise ConflictError(
                        "Cannot archive location with active child locations or non-retired APs."
                    )
                archiving = True
            values["status"] = status.value

        if not values:
            raise ValidationError("At least one updatable field must be provided.")

        values["updated_at"] = ensure_utc(self._clock())
        updated = await self._repository.update_location(
            principal.tenant_id,
            location_id,
            expected_row_version=row_version,
            values=values,
        )

        detail: dict[str, Any] = {
            "updated_fields": sorted(k for k in values if k != "updated_at"),
            "previous_row_version": row_version,
            "new_row_version": updated.row_version,
            "status": updated.status.value,
        }
        if norm_snapshot_ref is not None:
            detail["snapshot_ref"] = norm_snapshot_ref

        await self._write_audit(
            principal,
            action="nms.location.archive" if archiving else "nms.location.update",
            resource_type="location",
            resource_id=str(updated.location_id),
            detail=detail,
            correlation_id=correlation_id,
        )
        return updated

    async def archive_location(
        self,
        principal: AdminPrincipal,
        location_id: UUID,
        *,
        row_version: int,
        reason: str | None = None,
        snapshot_ref: str | None = None,
        correlation_id: str | None = None,
    ) -> LocationEntity:
        """Soft-archive a location (hard delete is forbidden)."""
        norm_reason = _validate_optional_clean_text(reason, "reason", max_len=256)
        updated = await self.update_location(
            principal,
            location_id,
            row_version=row_version,
            fields_set=frozenset({"status"}),
            status=LocationStatus.ARCHIVED,
            snapshot_ref=snapshot_ref,
            correlation_id=correlation_id,
        )
        if norm_reason is not None and self._audit_writer is not None:
            await self._write_audit(
                principal,
                action="nms.location.archive_note",
                resource_type="location",
                resource_id=str(updated.location_id),
                detail={
                    "reason": norm_reason,
                    "row_version": updated.row_version,
                },
                correlation_id=correlation_id,
            )
        return updated

    # --- Access Points soft CRUD ---

    async def list_access_points(
        self,
        principal: AdminPrincipal,
        *,
        location_id: UUID | None = None,
        include_descendants: bool = False,
        status: ApStatus | None = None,
        adapter_code: str | None = None,
        include_retired: bool = True,
    ) -> list[AccessPointView]:
        """List APs filtered by ``principal.tenant_id`` and ``principal.location_scope``."""
        by_id = await self._load_locations_map(principal.tenant_id)
        allowed_location_filter: set[UUID] | None = None
        if location_id is not None:
            target_loc = by_id.get(location_id)
            if target_loc is None:
                raise NotFoundError("Location not found.")
            ancestors = _build_ancestor_ids(location_id, by_id)
            principal.assert_location_access(location_id, ancestor_ids=ancestors)
            if include_descendants:
                by_parent: dict[UUID | None, list[LocationEntity]] = {}
                for loc in by_id.values():
                    by_parent.setdefault(loc.parent_id, []).append(loc)
                allowed_location_filter = _build_descendant_ids(location_id, by_parent)
            else:
                allowed_location_filter = {location_id}

        normalized_filter = adapter_code.strip().lower() if adapter_code is not None else None
        if normalized_filter == "":
            normalized_filter = None

        rows = await self._repository.list_access_points(principal.tenant_id)
        views: list[AccessPointView] = []
        for ap in rows:
            ap_loc = by_id.get(ap.location_id)
            if ap_loc is None:
                continue
            ancestors = _build_ancestor_ids(ap.location_id, by_id)
            if not principal.location_scope.allows_location(ap.location_id, ancestor_ids=ancestors):
                continue
            if (
                allowed_location_filter is not None
                and ap.location_id not in allowed_location_filter
            ):
                continue
            if status is not None and ap.status != status:
                continue
            if status is None and not include_retired and ap.status == ApStatus.RETIRED:
                continue
            if normalized_filter is not None and ap.vendor_code.lower() != normalized_filter:
                continue
            views.append(self._build_ap_view(ap))
        return views

    async def _get_authorized_ap(self, principal: AdminPrincipal, ap_id: UUID) -> AccessPointEntity:
        ap = await self._repository.get_access_point(principal.tenant_id, ap_id)
        if ap is None:
            raise NotFoundError("Access point not found.")
        by_id = await self._load_locations_map(principal.tenant_id)
        ancestors = _build_ancestor_ids(ap.location_id, by_id)
        principal.assert_location_access(ap.location_id, ancestor_ids=ancestors)
        return ap

    async def get_access_point(self, principal: AdminPrincipal, ap_id: UUID) -> AccessPointView:
        """Fetch one AP enforcing tenant isolation (404) and location scope (403)."""
        ap = await self._get_authorized_ap(principal, ap_id)
        return self._build_ap_view(ap)

    async def get_access_point_capabilities(
        self, principal: AdminPrincipal, ap_id: UUID
    ) -> CapabilityMatrixView:
        """Return truthful Capability Matrix for one AP (INV-3, INV-5)."""
        ap_view = await self.get_access_point(principal, ap_id)
        return ap_view.capability_matrix

    async def create_access_point(
        self,
        principal: AdminPrincipal,
        *,
        location_id: UUID,
        vendor_code: str,
        model_code: str | None = None,
        ap_identifier: str,
        ap_mac: str | None = None,
        ap_mac_hash: str | None = None,
        ssid_map: Mapping[str, Any] | None = None,
        allowed_grant_hosts_json: Sequence[Any],
        status: ApStatus = ApStatus.ACTIVE,
        snapshot_ref: str | None = None,
        correlation_id: str | None = None,
    ) -> AccessPointView:
        """Create an AP validated through ``AdapterRegistry`` with truthful initial state."""
        if status == ApStatus.RETIRED:
            raise ValidationError("Cannot create an access point directly in RETIRED status.")

        matrix = self._resolve_adapter_capabilities(vendor_code)
        norm_identifier = _validate_clean_text(
            ap_identifier, "ap_identifier", max_len=128, forbid_raw_mac=True
        )
        norm_model = _validate_optional_clean_text(
            model_code, "model_code", max_len=64, forbid_raw_mac=True
        )
        norm_ssid_map = _validate_ssid_map(ssid_map or {})
        norm_snapshot_ref = _validate_optional_clean_text(snapshot_ref, "snapshot_ref", max_len=128)
        try:
            norm_hosts = validate_allowed_grant_hosts(allowed_grant_hosts_json)
        except UnsafeApConfigurationError as exc:
            raise ValidationError(str(exc)) from exc
        await self._assert_grant_hosts_disjoint(principal.tenant_id, norm_hosts)

        resolved_mac_hash = self._resolve_ap_mac_hash(ap_mac=ap_mac, ap_mac_hash=ap_mac_hash)

        by_id = await self._load_locations_map(principal.tenant_id)
        target_loc = by_id.get(location_id)
        if target_loc is None:
            raise ValidationError("Location does not exist in this tenant.")
        ancestors = _build_ancestor_ids(location_id, by_id)
        principal.assert_location_access(location_id, ancestor_ids=ancestors)
        if target_loc.status == LocationStatus.ARCHIVED:
            raise ValidationError("Cannot bind an access point to an ARCHIVED location.")

        now_utc = ensure_utc(self._clock())
        entity = AccessPointEntity(
            ap_id=uuid.uuid4(),
            tenant_id=principal.tenant_id,
            location_id=location_id,
            vendor_code=matrix.vendor_code,
            model_code=norm_model,
            ap_identifier=norm_identifier,
            ap_mac_hash=resolved_mac_hash,
            ssid_map=norm_ssid_map,
            capability_profile_json=matrix.model_dump(mode="json"),
            allowed_grant_hosts_json=norm_hosts,
            adapter_version=matrix.adapter_version,
            health_state=ApHealthState.UNKNOWN,
            last_observed_at=None,
            status=status,
            created_at=now_utc,
            updated_at=now_utc,
            row_version=1,
        )
        stored = await self._repository.create_access_point(entity)

        detail: dict[str, Any] = {
            "location_id": str(stored.location_id),
            "vendor_code": stored.vendor_code,
            "model_code": stored.model_code,
            "ap_identifier": stored.ap_identifier,
            "status": stored.status.value,
            "allowed_grant_hosts_count": len(stored.allowed_grant_hosts_json),
            "ssid_count": len(stored.ssid_map),
            "has_ap_mac_hash": bool(stored.ap_mac_hash),
            "row_version": stored.row_version,
        }
        if norm_snapshot_ref is not None:
            detail["snapshot_ref"] = norm_snapshot_ref

        await self._write_audit(
            principal,
            action="nms.access_point.create",
            resource_type="access_point",
            resource_id=str(stored.ap_id),
            detail=detail,
            correlation_id=correlation_id,
        )
        return self._build_ap_view(stored)

    async def update_access_point(
        self,
        principal: AdminPrincipal,
        ap_id: UUID,
        *,
        row_version: int,
        fields_set: frozenset[str],
        location_id: UUID | None = None,
        vendor_code: str | None = None,
        model_code: str | None = None,
        ap_identifier: str | None = None,
        ap_mac: str | None = None,
        ap_mac_hash: str | None = None,
        ssid_map: Mapping[str, Any] | None = None,
        allowed_grant_hosts_json: Sequence[Any] | None = None,
        status: ApStatus | None = None,
        snapshot_ref: str | None = None,
        correlation_id: str | None = None,
    ) -> AccessPointView:
        """Update or retire an AP with optimistic locking (``row_version`` -> 409)."""
        current = await self._get_authorized_ap(principal, ap_id)
        norm_snapshot_ref = _validate_optional_clean_text(snapshot_ref, "snapshot_ref", max_len=128)
        values: dict[str, Any] = {}

        if "location_id" in fields_set:
            if location_id is None:
                raise ValidationError("location_id cannot be null.")
            by_id = await self._load_locations_map(principal.tenant_id)
            target_loc = by_id.get(location_id)
            if target_loc is None:
                raise ValidationError("Target location does not exist in this tenant.")
            ancestors = _build_ancestor_ids(location_id, by_id)
            principal.assert_location_access(location_id, ancestor_ids=ancestors)
            if target_loc.status == LocationStatus.ARCHIVED:
                raise ValidationError("Cannot bind an access point to an ARCHIVED location.")
            values["location_id"] = location_id

        if "vendor_code" in fields_set:
            adapter_code = vendor_code
            if adapter_code is None:
                raise ValidationError("vendor_code cannot be null.")
            matrix = self._resolve_adapter_capabilities(adapter_code)
            values["vendor_code"] = matrix.vendor_code
            values["capability_profile_json"] = matrix.model_dump(mode="json")
            values["adapter_version"] = matrix.adapter_version
            if matrix.tier2.get("fetch_telemetry") != CapabilityState.SUPPORTED:
                values["health_state"] = ApHealthState.UNKNOWN.value

        if "model_code" in fields_set:
            values["model_code"] = _validate_optional_clean_text(
                model_code, "model_code", max_len=64, forbid_raw_mac=True
            )

        if "ap_identifier" in fields_set:
            if ap_identifier is None:
                raise ValidationError("ap_identifier cannot be null.")
            values["ap_identifier"] = _validate_clean_text(
                ap_identifier, "ap_identifier", max_len=128, forbid_raw_mac=True
            )

        if "ap_mac" in fields_set or "ap_mac_hash" in fields_set:
            values["ap_mac_hash"] = self._resolve_ap_mac_hash(
                ap_mac=ap_mac if "ap_mac" in fields_set else None,
                ap_mac_hash=ap_mac_hash if "ap_mac_hash" in fields_set else None,
            )

        if "ssid_map" in fields_set:
            if ssid_map is None:
                raise ValidationError("ssid_map cannot be null.")
            values["ssid_map"] = _validate_ssid_map(ssid_map)

        if "allowed_grant_hosts_json" in fields_set:
            if allowed_grant_hosts_json is None:
                raise ValidationError("allowed_grant_hosts_json cannot be null.")
            try:
                norm_hosts = validate_allowed_grant_hosts(allowed_grant_hosts_json)
            except UnsafeApConfigurationError as exc:
                raise ValidationError(str(exc)) from exc
            await self._assert_grant_hosts_disjoint(principal.tenant_id, norm_hosts)
            values["allowed_grant_hosts_json"] = list(norm_hosts)

        retiring = False
        if "status" in fields_set:
            if status is None:
                raise ValidationError("status cannot be null.")
            if status == ApStatus.RETIRED and current.status != ApStatus.RETIRED:
                retiring = True
            values["status"] = status.value

        if not values:
            raise ValidationError("At least one updatable field must be provided.")

        values["updated_at"] = ensure_utc(self._clock())
        updated = await self._repository.update_access_point(
            principal.tenant_id,
            ap_id,
            expected_row_version=row_version,
            values=values,
        )

        detail: dict[str, Any] = {
            "updated_fields": sorted(k for k in values if k != "updated_at"),
            "previous_row_version": row_version,
            "new_row_version": updated.row_version,
            "status": updated.status.value,
        }
        if norm_snapshot_ref is not None:
            detail["snapshot_ref"] = norm_snapshot_ref

        await self._write_audit(
            principal,
            action="nms.access_point.retire" if retiring else "nms.access_point.update",
            resource_type="access_point",
            resource_id=str(updated.ap_id),
            detail=detail,
            correlation_id=correlation_id,
        )
        return self._build_ap_view(updated)

    async def retire_access_point(
        self,
        principal: AdminPrincipal,
        ap_id: UUID,
        *,
        row_version: int,
        reason: str | None = None,
        snapshot_ref: str | None = None,
        correlation_id: str | None = None,
    ) -> AccessPointView:
        """Soft-retire an access point (hard delete is forbidden)."""
        norm_reason = _validate_optional_clean_text(reason, "reason", max_len=256)
        updated = await self.update_access_point(
            principal,
            ap_id,
            row_version=row_version,
            fields_set=frozenset({"status"}),
            status=ApStatus.RETIRED,
            snapshot_ref=snapshot_ref,
            correlation_id=correlation_id,
        )
        if norm_reason is not None and self._audit_writer is not None:
            await self._write_audit(
                principal,
                action="nms.access_point.retire_note",
                resource_type="access_point",
                resource_id=str(updated.ap_id),
                detail={
                    "reason": norm_reason,
                    "row_version": updated.row_version,
                },
                correlation_id=correlation_id,
            )
        return updated

    # --- RADIUS Observation & Sessions ---

    async def list_ap_sessions(
        self,
        principal: AdminPrincipal,
        ap_id: UUID,
        *,
        lifecycle_state: SessionLifecycleState | None = None,
        observation_state: SessionObservationState | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> ApSessionsPage:
        """Return AP observation summary separately from ``network_sessions`` (INV-1, INV-3)."""
        if limit < 1 or limit > _MAX_SESSIONS_LIMIT:
            raise ValidationError(f"limit must be between 1 and {_MAX_SESSIONS_LIMIT}.")
        if offset < 0:
            raise ValidationError("offset must be non-negative.")

        ap_view = await self.get_access_point(principal, ap_id)
        now_utc = ensure_utc(self._clock())
        stale_s = self._nms_config.session_stale_seconds

        raw_sessions = await self._repository.list_ap_sessions(principal.tenant_id, ap_id)
        classified_views: list[ApSessionView] = []
        for sess in raw_sessions:
            if lifecycle_state is not None and sess.lifecycle_state != lifecycle_state:
                continue
            effective_obs, age_seconds = classify_nms_session_observation(
                sess,
                now=now_utc,
                stale_after_seconds=stale_s,
            )
            if observation_state is not None and effective_obs != observation_state:
                continue
            classified_views.append(
                ApSessionView(
                    session_id=sess.session_id,
                    attempt_id=sess.attempt_id,
                    ap_id=sess.ap_id,
                    external_session_id=sess.external_session_id,
                    lifecycle_state=sess.lifecycle_state,
                    observation_state=effective_obs,
                    stored_observation_state=sess.observation_state,
                    started_at=sess.started_at,
                    ended_at=sess.ended_at,
                    last_observed_at=sess.last_observed_at,
                    observation_age_seconds=age_seconds,
                    end_reason=sess.end_reason,
                    bytes_in=sess.bytes_in,
                    bytes_out=sess.bytes_out,
                    created_at=sess.created_at,
                    updated_at=sess.updated_at,
                )
            )

        page_items = classified_views[offset : offset + limit]
        return ApSessionsPage(
            ap_id=ap_view.ap_id,
            tenant_id=ap_view.tenant_id,
            ap_observation=ApObservationSummary(
                health_state=ap_view.health_state,
                telemetry_capability_state=ap_view.telemetry_capability_state,
                last_observed_at=ap_view.last_observed_at,
            ),
            stale_threshold_seconds=stale_s,
            data_as_of=now_utc,
            total=len(classified_views),
            limit=limit,
            offset=offset,
            items=page_items,
        )


__all__ = [
    "AuditWriter",
    "NmsInventoryService",
]
