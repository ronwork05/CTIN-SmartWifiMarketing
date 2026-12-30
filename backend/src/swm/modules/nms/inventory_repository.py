"""Persistence repositories for NMS soft CRUD inventory and RADIUS session observation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.dml import ReturningUpdate

from swm.core.errors import ConflictError, FailClosedError, NotFoundError, ValidationError
from swm.core.time import ensure_utc
from swm.db.enums import (
    ApHealthState,
    ApStatus,
    LocationStatus,
    LocationType,
    SessionLifecycleState,
    SessionObservationState,
)
from swm.db.models import AccessPoint, Location, NetworkSession
from swm.modules.nms.inventory_models import (
    AccessPointEntity,
    LocationEntity,
    NmsSessionRecord,
)

_UNIQUE_VIOLATION_SQLSTATE = "23505"
_CHECK_VIOLATION_SQLSTATE = "23514"
_FK_VIOLATION_SQLSTATE = "23503"


def _max_optional_utc(first: datetime | None, second: datetime | None) -> datetime | None:
    if first is None and second is None:
        return None
    if first is None:
        return ensure_utc(second) if second is not None else None
    if second is None:
        return ensure_utc(first)
    first_utc = ensure_utc(first)
    second_utc = ensure_utc(second)
    return first_utc if first_utc >= second_utc else second_utc


def _extract_sqlstate(exc: IntegrityError) -> str | None:
    orig = exc.orig
    if orig is None:
        return None
    for attr in ("sqlstate", "pgcode"):
        val = getattr(orig, attr, None)
        if isinstance(val, str) and val:
            return val
    return None


def _translate_integrity_error(
    exc: IntegrityError, *, resource: str
) -> ConflictError | ValidationError:
    sqlstate = _extract_sqlstate(exc)
    if sqlstate == _UNIQUE_VIOLATION_SQLSTATE:
        return ConflictError(
            f"{resource} already exists with the provided unique identifier.",
            rollback_required=True,
        )
    if sqlstate in (_CHECK_VIOLATION_SQLSTATE, _FK_VIOLATION_SQLSTATE):
        return ValidationError(
            f"{resource} violates database integrity constraints.",
            rollback_required=True,
        )
    return ConflictError(
        f"{resource} could not be persisted due to a constraint conflict.",
        rollback_required=True,
    )


def _orm_to_location_entity(row: Location) -> LocationEntity:
    return LocationEntity(
        location_id=row.location_id,
        tenant_id=row.tenant_id,
        parent_id=row.parent_id,
        location_code=row.location_code,
        name=row.name,
        type=LocationType(row.type),
        address=row.address,
        city_code=row.city_code,
        region_code=row.region_code,
        geo_lat=row.geo_lat,
        geo_lng=row.geo_lng,
        timezone=row.timezone,
        status=LocationStatus(row.status),
        created_at=ensure_utc(row.created_at),
        updated_at=ensure_utc(row.updated_at),
        row_version=row.row_version,
    )


def _orm_to_access_point_entity(
    row: AccessPoint,
    *,
    latest_session_observed_at: datetime | None = None,
) -> AccessPointEntity:
    effective_observed = _max_optional_utc(row.last_observed_at, latest_session_observed_at)
    return AccessPointEntity(
        ap_id=row.ap_id,
        tenant_id=row.tenant_id,
        location_id=row.location_id,
        vendor_code=row.vendor_code,
        model_code=row.model_code,
        ap_identifier=row.ap_identifier,
        ap_mac_hash=row.ap_mac_hash,
        ssid_map={str(k): str(v) for k, v in row.ssid_map.items()},
        capability_profile_json=dict(row.capability_profile_json),
        allowed_grant_hosts_json=tuple(str(h) for h in row.allowed_grant_hosts_json),
        adapter_version=row.adapter_version,
        health_state=ApHealthState(row.health_state),
        last_observed_at=effective_observed,
        status=ApStatus(row.status),
        created_at=ensure_utc(row.created_at),
        updated_at=ensure_utc(row.updated_at),
        row_version=row.row_version,
    )


def _orm_to_session_record(row: NetworkSession) -> NmsSessionRecord:
    return NmsSessionRecord(
        session_id=row.session_id,
        tenant_id=row.tenant_id,
        attempt_id=row.attempt_id,
        ap_id=row.ap_id,
        external_session_id=row.external_session_id,
        lifecycle_state=SessionLifecycleState(row.lifecycle_state),
        observation_state=SessionObservationState(row.observation_state),
        started_at=ensure_utc(row.started_at) if row.started_at is not None else None,
        ended_at=ensure_utc(row.ended_at) if row.ended_at is not None else None,
        last_observed_at=(
            ensure_utc(row.last_observed_at) if row.last_observed_at is not None else None
        ),
        end_reason=row.end_reason,
        bytes_in=row.bytes_in,
        bytes_out=row.bytes_out,
        created_at=ensure_utc(row.created_at),
        updated_at=ensure_utc(row.updated_at),
        row_version=row.row_version,
    )


class NmsInventoryRepository(Protocol):
    """Data-access protocol for tenant-isolated NMS soft CRUD and observation queries."""

    async def list_locations(self, tenant_id: UUID) -> Sequence[LocationEntity]: ...

    async def get_location(self, tenant_id: UUID, location_id: UUID) -> LocationEntity | None: ...

    async def create_location(self, entity: LocationEntity) -> LocationEntity: ...

    async def update_location(
        self,
        tenant_id: UUID,
        location_id: UUID,
        *,
        expected_row_version: int,
        values: Mapping[str, Any],
    ) -> LocationEntity: ...

    async def count_active_location_dependents(
        self, tenant_id: UUID, location_id: UUID
    ) -> tuple[int, int]: ...

    async def list_access_points(self, tenant_id: UUID) -> Sequence[AccessPointEntity]: ...

    async def get_access_point(self, tenant_id: UUID, ap_id: UUID) -> AccessPointEntity | None: ...

    async def create_access_point(self, entity: AccessPointEntity) -> AccessPointEntity: ...

    async def update_access_point(
        self,
        tenant_id: UUID,
        ap_id: UUID,
        *,
        expected_row_version: int,
        values: Mapping[str, Any],
    ) -> AccessPointEntity: ...

    async def list_ap_sessions(
        self, tenant_id: UUID, ap_id: UUID
    ) -> Sequence[NmsSessionRecord]: ...


class SqlAlchemyNmsInventoryRepository:
    """Async SQLAlchemy implementation backed by PostgreSQL 16 (no hard deletes)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def build_access_point_with_observed_query(
        tenant_id: UUID,
        *,
        ap_id: UUID | None = None,
    ) -> Select[AccessPoint, datetime | None]:
        """Select AP rows joined with ``MAX(network_sessions.last_observed_at)``."""
        obs_subq = (
            select(
                NetworkSession.tenant_id.label("tenant_id"),
                NetworkSession.ap_id.label("ap_id"),
                func.max(NetworkSession.last_observed_at).label("latest_session_observed_at"),
            )
            .where(NetworkSession.tenant_id == tenant_id)
            .group_by(NetworkSession.tenant_id, NetworkSession.ap_id)
            .subquery("ap_session_obs")
        )
        stmt = (
            select(AccessPoint, obs_subq.c.latest_session_observed_at)
            .outerjoin(
                obs_subq,
                (AccessPoint.tenant_id == obs_subq.c.tenant_id)
                & (AccessPoint.ap_id == obs_subq.c.ap_id),
            )
            .where(AccessPoint.tenant_id == tenant_id)
            .order_by(AccessPoint.created_at.asc(), AccessPoint.ap_identifier.asc())
        )
        if ap_id is not None:
            stmt = stmt.where(AccessPoint.ap_id == ap_id)
        return stmt

    @staticmethod
    def build_location_update_statement(
        tenant_id: UUID,
        location_id: UUID,
        *,
        expected_row_version: int,
        values: Mapping[str, Any],
    ) -> ReturningUpdate[Location]:
        """Build atomic optimistic-lock UPDATE statement for ``locations``."""
        update_values = dict(values)
        update_values["row_version"] = expected_row_version + 1
        return (
            update(Location)
            .where(
                Location.tenant_id == tenant_id,
                Location.location_id == location_id,
                Location.row_version == expected_row_version,
            )
            .values(**update_values)
            .returning(Location)
        )

    @staticmethod
    def build_access_point_update_statement(
        tenant_id: UUID,
        ap_id: UUID,
        *,
        expected_row_version: int,
        values: Mapping[str, Any],
    ) -> ReturningUpdate[AccessPoint]:
        """Build atomic optimistic-lock UPDATE statement for ``access_points``."""
        update_values = dict(values)
        update_values["row_version"] = expected_row_version + 1
        return (
            update(AccessPoint)
            .where(
                AccessPoint.tenant_id == tenant_id,
                AccessPoint.ap_id == ap_id,
                AccessPoint.row_version == expected_row_version,
            )
            .values(**update_values)
            .returning(AccessPoint)
        )

    async def list_locations(self, tenant_id: UUID) -> Sequence[LocationEntity]:
        stmt = (
            select(Location)
            .where(Location.tenant_id == tenant_id)
            .order_by(Location.created_at.asc(), Location.location_code.asc())
        )
        try:
            rows = (await self._session.scalars(stmt)).all()
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while listing locations.", rollback_required=True
            ) from exc
        return [_orm_to_location_entity(row) for row in rows]

    async def get_location(self, tenant_id: UUID, location_id: UUID) -> LocationEntity | None:
        stmt = select(Location).where(
            Location.tenant_id == tenant_id,
            Location.location_id == location_id,
        )
        try:
            row = await self._session.scalar(stmt)
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while fetching location.", rollback_required=True
            ) from exc
        return _orm_to_location_entity(row) if row is not None else None

    async def create_location(self, entity: LocationEntity) -> LocationEntity:
        row = Location(
            location_id=entity.location_id,
            tenant_id=entity.tenant_id,
            parent_id=entity.parent_id,
            location_code=entity.location_code,
            name=entity.name,
            type=entity.type.value,
            address=entity.address,
            city_code=entity.city_code,
            region_code=entity.region_code,
            geo_lat=entity.geo_lat,
            geo_lng=entity.geo_lng,
            timezone=entity.timezone,
            status=entity.status.value,
            created_at=ensure_utc(entity.created_at),
            updated_at=ensure_utc(entity.updated_at),
            row_version=entity.row_version,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
                await self._session.refresh(row)
        except IntegrityError as exc:
            raise _translate_integrity_error(exc, resource="Location") from exc
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while creating location.", rollback_required=True
            ) from exc
        return _orm_to_location_entity(row)

    async def update_location(
        self,
        tenant_id: UUID,
        location_id: UUID,
        *,
        expected_row_version: int,
        values: Mapping[str, Any],
    ) -> LocationEntity:
        stmt = self.build_location_update_statement(
            tenant_id,
            location_id,
            expected_row_version=expected_row_version,
            values=values,
        )
        try:
            async with self._session.begin_nested():
                row = (await self._session.execute(stmt)).scalar_one_or_none()
        except IntegrityError as exc:
            raise _translate_integrity_error(exc, resource="Location") from exc
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while updating location.", rollback_required=True
            ) from exc

        if row is not None:
            return _orm_to_location_entity(row)

        existing = await self.get_location(tenant_id, location_id)
        if existing is not None:
            raise ConflictError(
                "Resource was modified concurrently; refresh and retry with latest row_version.",
                rollback_required=True,
            )
        raise NotFoundError("Location not found.", rollback_required=True)

    async def count_active_location_dependents(
        self, tenant_id: UUID, location_id: UUID
    ) -> tuple[int, int]:
        child_stmt = (
            select(func.count())
            .select_from(Location)
            .where(
                Location.tenant_id == tenant_id,
                Location.parent_id == location_id,
                Location.status != LocationStatus.ARCHIVED.value,
            )
        )
        ap_stmt = (
            select(func.count())
            .select_from(AccessPoint)
            .where(
                AccessPoint.tenant_id == tenant_id,
                AccessPoint.location_id == location_id,
                AccessPoint.status != ApStatus.RETIRED.value,
            )
        )
        try:
            child_count = int(await self._session.scalar(child_stmt) or 0)
            ap_count = int(await self._session.scalar(ap_stmt) or 0)
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while checking location dependents.", rollback_required=True
            ) from exc
        return child_count, ap_count

    async def list_access_points(self, tenant_id: UUID) -> Sequence[AccessPointEntity]:
        stmt = self.build_access_point_with_observed_query(tenant_id)
        try:
            rows = (await self._session.execute(stmt)).all()
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while listing access points.", rollback_required=True
            ) from exc
        return [
            _orm_to_access_point_entity(ap_row, latest_session_observed_at=latest_obs)
            for ap_row, latest_obs in rows
        ]

    async def get_access_point(self, tenant_id: UUID, ap_id: UUID) -> AccessPointEntity | None:
        stmt = self.build_access_point_with_observed_query(tenant_id, ap_id=ap_id)
        try:
            row = (await self._session.execute(stmt)).one_or_none()
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while fetching access point.", rollback_required=True
            ) from exc
        if row is None:
            return None
        ap_row, latest_obs = row
        return _orm_to_access_point_entity(ap_row, latest_session_observed_at=latest_obs)

    async def create_access_point(self, entity: AccessPointEntity) -> AccessPointEntity:
        row = AccessPoint(
            ap_id=entity.ap_id,
            tenant_id=entity.tenant_id,
            location_id=entity.location_id,
            vendor_code=entity.vendor_code,
            model_code=entity.model_code,
            ap_identifier=entity.ap_identifier,
            ap_mac_hash=entity.ap_mac_hash,
            ssid_map=dict(entity.ssid_map),
            capability_profile_json=dict(entity.capability_profile_json),
            allowed_grant_hosts_json=list(entity.allowed_grant_hosts_json),
            adapter_version=entity.adapter_version,
            health_state=entity.health_state.value,
            last_observed_at=(
                ensure_utc(entity.last_observed_at) if entity.last_observed_at is not None else None
            ),
            status=entity.status.value,
            created_at=ensure_utc(entity.created_at),
            updated_at=ensure_utc(entity.updated_at),
            row_version=entity.row_version,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
                await self._session.refresh(row)
        except IntegrityError as exc:
            raise _translate_integrity_error(exc, resource="Access point") from exc
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while creating access point.", rollback_required=True
            ) from exc
        return _orm_to_access_point_entity(row)

    async def update_access_point(
        self,
        tenant_id: UUID,
        ap_id: UUID,
        *,
        expected_row_version: int,
        values: Mapping[str, Any],
    ) -> AccessPointEntity:
        stmt = self.build_access_point_update_statement(
            tenant_id,
            ap_id,
            expected_row_version=expected_row_version,
            values=values,
        )
        try:
            async with self._session.begin_nested():
                row = (await self._session.execute(stmt)).scalar_one_or_none()
        except IntegrityError as exc:
            raise _translate_integrity_error(exc, resource="Access point") from exc
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while updating access point.", rollback_required=True
            ) from exc

        if row is not None:
            refreshed = await self.get_access_point(tenant_id, ap_id)
            return refreshed if refreshed is not None else _orm_to_access_point_entity(row)

        existing = await self.get_access_point(tenant_id, ap_id)
        if existing is not None:
            raise ConflictError(
                "Resource was modified concurrently; refresh and retry with latest row_version.",
                rollback_required=True,
            )
        raise NotFoundError("Access point not found.", rollback_required=True)

    async def list_ap_sessions(self, tenant_id: UUID, ap_id: UUID) -> Sequence[NmsSessionRecord]:
        order_ts = func.coalesce(
            NetworkSession.last_observed_at,
            NetworkSession.started_at,
            NetworkSession.created_at,
        )
        stmt = (
            select(NetworkSession)
            .where(
                NetworkSession.tenant_id == tenant_id,
                NetworkSession.ap_id == ap_id,
            )
            .order_by(order_ts.desc(), NetworkSession.created_at.desc())
        )
        try:
            rows = (await self._session.scalars(stmt)).all()
        except SQLAlchemyError as exc:
            raise FailClosedError(
                "Database unavailable while listing AP sessions.", rollback_required=True
            ) from exc
        return [_orm_to_session_record(row) for row in rows]


class InMemoryNmsInventoryRepository:
    """In-memory test repository mirroring PostgreSQL uniqueness and optimistic locking."""

    def __init__(
        self,
        *,
        locations: Sequence[LocationEntity] = (),
        access_points: Sequence[AccessPointEntity] = (),
        sessions: Sequence[NmsSessionRecord] = (),
    ) -> None:
        self._locations: dict[UUID, LocationEntity] = {loc.location_id: loc for loc in locations}
        self._access_points: dict[UUID, AccessPointEntity] = {ap.ap_id: ap for ap in access_points}
        self._sessions: dict[UUID, NmsSessionRecord] = {s.session_id: s for s in sessions}

    def add_session(self, session_record: NmsSessionRecord) -> None:
        """Seed a session row for observation unit tests."""
        self._sessions[session_record.session_id] = session_record

    def _effective_ap(self, ap: AccessPointEntity) -> AccessPointEntity:
        latest = ap.last_observed_at
        for sess in self._sessions.values():
            if sess.tenant_id == ap.tenant_id and sess.ap_id == ap.ap_id:
                latest = _max_optional_utc(latest, sess.last_observed_at)
        return ap.model_copy(update={"last_observed_at": latest})

    async def list_locations(self, tenant_id: UUID) -> Sequence[LocationEntity]:
        items = [loc for loc in self._locations.values() if loc.tenant_id == tenant_id]
        return sorted(items, key=lambda item: (item.created_at, item.location_code))

    async def get_location(self, tenant_id: UUID, location_id: UUID) -> LocationEntity | None:
        loc = self._locations.get(location_id)
        if loc is None or loc.tenant_id != tenant_id:
            return None
        return loc

    async def create_location(self, entity: LocationEntity) -> LocationEntity:
        for existing in self._locations.values():
            if (
                existing.tenant_id == entity.tenant_id
                and existing.location_code == entity.location_code
            ):
                raise ConflictError("Location already exists with the provided unique identifier.")
        self._locations[entity.location_id] = entity
        return entity

    async def update_location(
        self,
        tenant_id: UUID,
        location_id: UUID,
        *,
        expected_row_version: int,
        values: Mapping[str, Any],
    ) -> LocationEntity:
        current = self._locations.get(location_id)
        if current is None or current.tenant_id != tenant_id:
            raise NotFoundError("Location not found.")
        if current.row_version != expected_row_version:
            raise ConflictError(
                "Resource was modified concurrently; refresh and retry with the latest row_version."
            )
        new_code = values.get("location_code", current.location_code)
        for other in self._locations.values():
            if (
                other.location_id != location_id
                and other.tenant_id == tenant_id
                and other.location_code == new_code
            ):
                raise ConflictError("Location already exists with the provided unique identifier.")
        updates = dict(values)
        if "type" in updates and isinstance(updates["type"], str):
            updates["type"] = LocationType(updates["type"])
        if "status" in updates and isinstance(updates["status"], str):
            updates["status"] = LocationStatus(updates["status"])
        updates["row_version"] = expected_row_version + 1
        updated = current.model_copy(update=updates)
        self._locations[location_id] = updated
        return updated

    async def count_active_location_dependents(
        self, tenant_id: UUID, location_id: UUID
    ) -> tuple[int, int]:
        active_children = sum(
            1
            for loc in self._locations.values()
            if loc.tenant_id == tenant_id
            and loc.parent_id == location_id
            and loc.status != LocationStatus.ARCHIVED
        )
        active_aps = sum(
            1
            for ap in self._access_points.values()
            if ap.tenant_id == tenant_id
            and ap.location_id == location_id
            and ap.status != ApStatus.RETIRED
        )
        return active_children, active_aps

    async def list_access_points(self, tenant_id: UUID) -> Sequence[AccessPointEntity]:
        items = [
            self._effective_ap(ap)
            for ap in self._access_points.values()
            if ap.tenant_id == tenant_id
        ]
        return sorted(items, key=lambda item: (item.created_at, item.ap_identifier))

    async def get_access_point(self, tenant_id: UUID, ap_id: UUID) -> AccessPointEntity | None:
        ap = self._access_points.get(ap_id)
        if ap is None or ap.tenant_id != tenant_id:
            return None
        return self._effective_ap(ap)

    async def create_access_point(self, entity: AccessPointEntity) -> AccessPointEntity:
        for existing in self._access_points.values():
            if (
                existing.tenant_id == entity.tenant_id
                and existing.vendor_code == entity.vendor_code
                and existing.ap_identifier == entity.ap_identifier
            ):
                raise ConflictError(
                    "Access point already exists with the provided unique identifier."
                )
        self._access_points[entity.ap_id] = entity
        return self._effective_ap(entity)

    async def update_access_point(
        self,
        tenant_id: UUID,
        ap_id: UUID,
        *,
        expected_row_version: int,
        values: Mapping[str, Any],
    ) -> AccessPointEntity:
        current = self._access_points.get(ap_id)
        if current is None or current.tenant_id != tenant_id:
            raise NotFoundError("Access point not found.")
        if current.row_version != expected_row_version:
            raise ConflictError(
                "Resource was modified concurrently; refresh and retry with the latest row_version."
            )
        new_vendor = values.get("vendor_code", current.vendor_code)
        new_identifier = values.get("ap_identifier", current.ap_identifier)
        for other in self._access_points.values():
            if (
                other.ap_id != ap_id
                and other.tenant_id == tenant_id
                and other.vendor_code == new_vendor
                and other.ap_identifier == new_identifier
            ):
                raise ConflictError(
                    "Access point already exists with the provided unique identifier."
                )
        updates = dict(values)
        if "status" in updates and isinstance(updates["status"], str):
            updates["status"] = ApStatus(updates["status"])
        if "health_state" in updates and isinstance(updates["health_state"], str):
            updates["health_state"] = ApHealthState(updates["health_state"])
        if "allowed_grant_hosts_json" in updates:
            updates["allowed_grant_hosts_json"] = tuple(updates["allowed_grant_hosts_json"])
        if "ssid_map" in updates:
            updates["ssid_map"] = dict(updates["ssid_map"])
        if "capability_profile_json" in updates:
            updates["capability_profile_json"] = dict(updates["capability_profile_json"])
        updates["row_version"] = expected_row_version + 1
        updated = current.model_copy(update=updates)
        self._access_points[ap_id] = updated
        return self._effective_ap(updated)

    async def list_ap_sessions(self, tenant_id: UUID, ap_id: UUID) -> Sequence[NmsSessionRecord]:
        items = [
            sess
            for sess in self._sessions.values()
            if sess.tenant_id == tenant_id and sess.ap_id == ap_id
        ]
        return sorted(
            items,
            key=lambda s: (
                ensure_utc(s.last_observed_at or s.started_at or s.created_at),
                ensure_utc(s.created_at),
            ),
            reverse=True,
        )


__all__ = [
    "InMemoryNmsInventoryRepository",
    "NmsInventoryRepository",
    "SqlAlchemyNmsInventoryRepository",
]
