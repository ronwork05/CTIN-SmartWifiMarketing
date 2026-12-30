"""Server-side RBAC principal, permission checks, and tenant/location scope enforcement."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from swm.core.errors import ForbiddenError
from swm.db.enums import AdminPermission


class LocationScope(BaseModel):
    """Normalized membership location scope (`all=True` or explicit location UUID allowlist)."""

    model_config = ConfigDict(frozen=True)

    all: bool = False
    location_ids: tuple[UUID, ...] = ()

    @classmethod
    def from_jsonb(cls, raw: Mapping[str, Any] | None) -> LocationScope:
        """Parse DB JSONB ``location_scope`` with Fail-Closed defaults on invalid input."""
        if not isinstance(raw, Mapping):
            return cls(all=False, location_ids=())
        allow_all = raw.get("all") is True
        raw_ids = raw.get("location_ids")
        parsed_ids: list[UUID] = []
        if isinstance(raw_ids, list | tuple | set):
            for item in raw_ids:
                if isinstance(item, UUID):
                    parsed_ids.append(item)
                elif isinstance(item, str):
                    try:
                        parsed_ids.append(UUID(item.strip()))
                    except ValueError:
                        return cls(all=False, location_ids=())
                else:
                    return cls(all=False, location_ids=())
        deduped = tuple(dict.fromkeys(parsed_ids))
        return cls(all=allow_all, location_ids=deduped)

    def allows_location(
        self,
        location_id: UUID,
        *,
        ancestor_ids: Iterable[UUID] = (),
    ) -> bool:
        """Return True if ``location_id`` or any of its ancestors is within scope."""
        if self.all:
            return True
        if not self.location_ids:
            return False
        allowed = set(self.location_ids)
        if location_id in allowed:
            return True
        return any(ancestor in allowed for ancestor in ancestor_ids)

    def to_dict(self) -> dict[str, Any]:
        """Serialize scope for JSON API responses."""
        return {
            "all": self.all,
            "location_ids": [str(loc_id) for loc_id in self.location_ids],
        }


def _perm_str(permission: AdminPermission | str) -> str:
    return permission.value if isinstance(permission, AdminPermission) else permission


class AdminPrincipal(BaseModel):
    """Server-authoritative authenticated admin context bound to one active membership."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    email: str
    display_name: str
    tenant_id: UUID
    membership_id: UUID
    roles: tuple[str, ...]
    permissions: frozenset[str]
    location_scope: LocationScope
    user_auth_version: int
    membership_auth_version: int
    session_jti: str
    mfa_required: bool = False

    def has_permission(self, permission: AdminPermission | str) -> bool:
        """Return True if principal possesses ``permission``."""
        return _perm_str(permission) in self.permissions

    def has_all_permissions(self, permissions: Iterable[AdminPermission | str]) -> bool:
        """Return True if principal possesses every permission in ``permissions``."""
        return all(self.has_permission(p) for p in permissions)

    def assert_permission(self, permission: AdminPermission | str) -> None:
        """Raise ``ForbiddenError`` when ``permission`` is absent."""
        perm = _perm_str(permission)
        if perm not in self.permissions:
            raise ForbiddenError("Insufficient permissions for this operation.")

    def assert_tenant_access(self, tenant_id: UUID) -> None:
        """Raise ``ForbiddenError`` when target ``tenant_id`` differs from principal tenant."""
        if tenant_id != self.tenant_id:
            raise ForbiddenError("Cross-tenant access denied.")

    def assert_location_access(
        self,
        location_id: UUID,
        *,
        ancestor_ids: Iterable[UUID] = (),
    ) -> None:
        """Raise ``ForbiddenError`` when target location is outside ``location_scope``."""
        if not self.location_scope.allows_location(location_id, ancestor_ids=ancestor_ids):
            raise ForbiddenError("Location is outside your authorized scope.")


__all__ = ["AdminPrincipal", "LocationScope"]
