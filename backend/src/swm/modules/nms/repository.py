"""Repository protocol and SQLAlchemy async implementation for NMS."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import Select, literal, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from swm.core.errors import FailClosedError
from swm.db.enums import ApStatus, LocationStatus, LocationType, TenantStatus
from swm.db.models import AccessPoint, Location, Tenant
from swm.modules.nms.errors import UnsafeApConfigurationError
from swm.modules.nms.models import (
    AccessPointRecord,
    ApBindingBundle,
    LocationRecord,
    TenantRecord,
)

_MAX_LOCATION_DEPTH = 32


class ApRepository(Protocol):
    """Persistence boundary for resolving AP bindings and location hierarchies."""

    async def find_by_vendor_and_identifier(
        self, vendor_code: str, ap_identifier: str
    ) -> Sequence[ApBindingBundle]: ...

    async def get_location_ancestors(
        self, tenant_id: uuid.UUID, location_id: uuid.UUID
    ) -> Sequence[LocationRecord]: ...


def _to_tenant_record(row: Tenant) -> TenantRecord:
    return TenantRecord(
        tenant_id=row.tenant_id,
        tenant_code=row.tenant_code,
        status=TenantStatus(row.status),
        timezone=row.timezone,
        locale=row.locale,
        mac_hash_key_ref=row.mac_hash_key_ref,
    )


def _to_location_record(row: Location) -> LocationRecord:
    return LocationRecord(
        location_id=row.location_id,
        tenant_id=row.tenant_id,
        parent_id=row.parent_id,
        location_code=row.location_code,
        type=LocationType(row.type),
        timezone=row.timezone,
        status=LocationStatus(row.status),
    )


def _to_ap_record(row: AccessPoint) -> AccessPointRecord:
    raw_groups = row.capability_profile_json.get("ap_groups", ())
    ap_groups: tuple[str, ...] = (
        tuple(str(g).strip() for g in raw_groups if isinstance(g, str) and g.strip())
        if isinstance(raw_groups, list | tuple)
        else ()
    )
    return AccessPointRecord(
        ap_id=row.ap_id,
        tenant_id=row.tenant_id,
        location_id=row.location_id,
        vendor_code=row.vendor_code,
        ap_identifier=row.ap_identifier,
        ap_mac_hash=row.ap_mac_hash,
        ssid_map=dict(row.ssid_map),
        capability_profile_json=dict(row.capability_profile_json),
        allowed_grant_hosts_json=tuple(row.allowed_grant_hosts_json),
        adapter_version=row.adapter_version,
        status=ApStatus(row.status),
        ap_groups=ap_groups,
    )


class SqlAlchemyApRepository:
    """Async SQLAlchemy implementation of ApRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def build_binding_query(
        vendor_code: str, ap_identifier: str
    ) -> Select[AccessPoint, Location, Tenant]:
        """Build tenant-isolated join query for (vendor_code, ap_identifier)."""
        normalized_vendor = vendor_code.strip().lower()
        return (
            select(AccessPoint, Location, Tenant)
            .join(
                Location,
                (AccessPoint.tenant_id == Location.tenant_id)
                & (AccessPoint.location_id == Location.location_id),
            )
            .join(Tenant, AccessPoint.tenant_id == Tenant.tenant_id)
            .where(
                AccessPoint.vendor_code == normalized_vendor,
                AccessPoint.ap_identifier == ap_identifier,
            )
        )

    @staticmethod
    def build_location_ancestors_query(
        tenant_id: uuid.UUID, location_id: uuid.UUID
    ) -> Select[Location]:
        """Build single-query recursive CTE fetching location + ancestors up to depth cap."""
        base = (
            select(
                Location.location_id.label("location_id"),
                Location.parent_id.label("parent_id"),
                literal(0).label("depth"),
            )
            .where(
                Location.tenant_id == tenant_id,
                Location.location_id == location_id,
            )
            .cte(name="loc_ancestors", recursive=True)
        )
        recursive_step = (
            select(
                Location.location_id,
                Location.parent_id,
                (base.c.depth + 1).label("depth"),
            )
            .join(
                base,
                (Location.tenant_id == tenant_id) & (Location.location_id == base.c.parent_id),
            )
            .where(base.c.depth <= _MAX_LOCATION_DEPTH)
        )
        ancestors_cte = base.union_all(recursive_step)
        return (
            select(Location)
            .join(
                ancestors_cte,
                (Location.tenant_id == tenant_id)
                & (Location.location_id == ancestors_cte.c.location_id),
            )
            .order_by(ancestors_cte.c.depth.asc())
        )

    async def find_by_vendor_and_identifier(
        self, vendor_code: str, ap_identifier: str
    ) -> Sequence[ApBindingBundle]:
        stmt = self.build_binding_query(vendor_code, ap_identifier)
        try:
            result = await self._session.execute(stmt)
            rows = result.all()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while resolving AP binding.") from exc

        return [
            ApBindingBundle(
                tenant=_to_tenant_record(tenant),
                location=_to_location_record(location),
                access_point=_to_ap_record(ap),
            )
            for ap, location, tenant in rows
        ]

    async def get_location_ancestors(
        self, tenant_id: uuid.UUID, location_id: uuid.UUID
    ) -> Sequence[LocationRecord]:
        """Fetch location and ancestors in one recursive CTE query, bounded by depth."""
        stmt = self.build_location_ancestors_query(tenant_id, location_id)
        try:
            rows = (await self._session.scalars(stmt)).all()
        except SQLAlchemyError as exc:
            raise FailClosedError("Database unavailable while resolving location chain.") from exc

        if len(rows) > _MAX_LOCATION_DEPTH:
            raise UnsafeApConfigurationError("Location hierarchy exceeds maximum depth.")

        return [_to_location_record(row) for row in rows]


__all__ = [
    "ApRepository",
    "SqlAlchemyApRepository",
]
