"""Admin authentication service, repositories, session revocation, and MFA gate (CP2-01)."""

from __future__ import annotations

import secrets
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from swm.core.auth_config import AuthConfig
from swm.core.auth_ratelimit import LoginRateLimiter
from swm.core.auth_rbac import AdminPrincipal, LocationScope
from swm.core.auth_security import (
    SessionTokenClaims,
    create_admin_csrf_token,
    create_session_token,
    get_dummy_password_hash,
    verify_password,
    verify_session_token,
    verify_totp_code,
)
from swm.core.crypto import AesGcmCipher, CryptoError
from swm.core.errors import ForbiddenError, RateLimitError, UnauthenticatedError
from swm.core.time import ensure_utc, utc_now
from swm.db.enums import AuditOutcome, MembershipStatus, TenantStatus, UserStatus
from swm.db.models import Membership, Role, Tenant, User

_GENERIC_LOGIN_FAILURE = "Invalid credentials."


class LoginRateLimitError(RateLimitError):
    """Rate-limit error carrying ``retry_after_seconds`` for HTTP Retry-After header."""

    def __init__(self, *, retry_after_seconds: int) -> None:
        self.retry_after_seconds = max(1, retry_after_seconds)
        super().__init__("Too many login attempts. Please try again later.")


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


class UserRecord(BaseModel):
    """Read-only projection of ``users``."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    email: str
    display_name: str
    password_hash: str
    status: UserStatus
    auth_version: int
    mfa_enabled: bool = False
    mfa_secret_enc: str | None = None
    last_login_at: datetime | None = None


class RoleRecord(BaseModel):
    """Read-only projection of ``roles``."""

    model_config = ConfigDict(frozen=True)

    role_id: UUID
    tenant_id: UUID | None
    name: str
    permissions: tuple[str, ...]


class MembershipRecord(BaseModel):
    """Read-only projection of ``memberships``."""

    model_config = ConfigDict(frozen=True)

    membership_id: UUID
    tenant_id: UUID
    user_id: UUID
    role_ids: tuple[UUID, ...]
    location_scope: dict[str, Any]
    status: MembershipStatus
    auth_version: int


class LoginResult(BaseModel):
    """Authenticated session artifacts produced by ``AuthService.login``."""

    model_config = ConfigDict(frozen=True)

    principal: AdminPrincipal
    session_value: str
    csrf_value: str
    max_age_seconds: int


class AuthRepository(Protocol):
    """Data-access contract for authentication and RBAC resolution."""

    async def get_user_by_email(self, normalized_email: str) -> UserRecord | None: ...

    async def get_user_by_id(self, user_id: UUID) -> UserRecord | None: ...

    async def list_memberships_for_user(
        self, user_id: UUID
    ) -> Sequence[tuple[MembershipRecord, TenantStatus]]: ...

    async def get_membership_by_id(self, membership_id: UUID) -> MembershipRecord | None: ...

    async def get_tenant_status(self, tenant_id: UUID) -> TenantStatus | None: ...

    async def get_roles_for_tenant(
        self, tenant_id: UUID, role_ids: Sequence[UUID]
    ) -> Sequence[RoleRecord]: ...

    async def update_last_login(self, user_id: UUID, login_at: datetime) -> None: ...

    async def bump_membership_auth_version(self, membership_id: UUID) -> int: ...

    async def bump_user_auth_version(self, user_id: UUID) -> int: ...


def _to_user_record(row: User) -> UserRecord:
    return UserRecord(
        user_id=row.user_id,
        email=row.email,
        display_name=row.display_name,
        password_hash=row.password_hash,
        status=UserStatus(row.status),
        auth_version=row.auth_version,
        mfa_enabled=row.mfa_enabled,
        mfa_secret_enc=row.mfa_secret_enc,
        last_login_at=ensure_utc(row.last_login_at) if row.last_login_at is not None else None,
    )


def _to_membership_record(row: Membership) -> MembershipRecord:
    return MembershipRecord(
        membership_id=row.membership_id,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        role_ids=tuple(row.role_ids),
        location_scope=dict(row.location_scope),
        status=MembershipStatus(row.status),
        auth_version=row.auth_version,
    )


def _to_role_record(row: Role) -> RoleRecord:
    return RoleRecord(
        role_id=row.role_id,
        tenant_id=row.tenant_id,
        name=row.name,
        permissions=tuple(row.permissions),
    )


class SqlAlchemyAuthRepository:
    """PostgreSQL/SQLAlchemy 2.0 async repository for ``users``, ``roles``, ``memberships``."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_user_by_email(self, normalized_email: str) -> UserRecord | None:
        stmt = select(User).where(User.email == normalized_email)
        row = await self._session.scalar(stmt)
        return _to_user_record(row) if row is not None else None

    async def get_user_by_id(self, user_id: UUID) -> UserRecord | None:
        row = await self._session.get(User, user_id)
        return _to_user_record(row) if row is not None else None

    async def list_memberships_for_user(
        self, user_id: UUID
    ) -> Sequence[tuple[MembershipRecord, TenantStatus]]:
        stmt = (
            select(Membership, Tenant.status)
            .join(Tenant, Tenant.tenant_id == Membership.tenant_id)
            .where(Membership.user_id == user_id)
            .order_by(Membership.created_at.asc(), Membership.membership_id.asc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [(_to_membership_record(m), TenantStatus(ts)) for m, ts in rows]

    async def get_membership_by_id(self, membership_id: UUID) -> MembershipRecord | None:
        row = await self._session.get(Membership, membership_id)
        return _to_membership_record(row) if row is not None else None

    async def get_tenant_status(self, tenant_id: UUID) -> TenantStatus | None:
        raw_status = await self._session.scalar(
            select(Tenant.status).where(Tenant.tenant_id == tenant_id)
        )
        return TenantStatus(raw_status) if raw_status is not None else None

    async def get_roles_for_tenant(
        self, tenant_id: UUID, role_ids: Sequence[UUID]
    ) -> Sequence[RoleRecord]:
        if not role_ids:
            return ()
        stmt = (
            select(Role)
            .where(
                Role.role_id.in_(list(role_ids)),
                or_(Role.tenant_id.is_(None), Role.tenant_id == tenant_id),
            )
            .order_by(Role.name.asc())
        )
        rows = (await self._session.scalars(stmt)).all()
        return [_to_role_record(r) for r in rows]

    async def update_last_login(self, user_id: UUID, login_at: datetime) -> None:
        await self._session.execute(
            update(User).where(User.user_id == user_id).values(last_login_at=ensure_utc(login_at))
        )

    async def bump_membership_auth_version(self, membership_id: UUID) -> int:
        stmt = (
            update(Membership)
            .where(Membership.membership_id == membership_id)
            .values(auth_version=Membership.auth_version + 1)
            .returning(Membership.auth_version)
        )
        new_version = await self._session.scalar(stmt)
        if new_version is None:
            raise UnauthenticatedError("Session membership no longer exists.")
        return int(new_version)

    async def bump_user_auth_version(self, user_id: UUID) -> int:
        stmt = (
            update(User)
            .where(User.user_id == user_id)
            .values(auth_version=User.auth_version + 1)
            .returning(User.auth_version)
        )
        new_version = await self._session.scalar(stmt)
        if new_version is None:
            raise UnauthenticatedError("User no longer exists.")
        return int(new_version)


class InMemoryAuthRepository:
    """In-memory ``AuthRepository`` double for isolated unit and API tests."""

    def __init__(
        self,
        *,
        users: Sequence[UserRecord] = (),
        roles: Sequence[RoleRecord] = (),
        memberships: Sequence[MembershipRecord] = (),
        tenant_statuses: Mapping[UUID, TenantStatus] | None = None,
    ) -> None:
        self.users: dict[UUID, UserRecord] = {u.user_id: u for u in users}
        self.roles: dict[UUID, RoleRecord] = {r.role_id: r for r in roles}
        self.memberships: dict[UUID, MembershipRecord] = {m.membership_id: m for m in memberships}
        self.tenant_statuses: dict[UUID, TenantStatus] = (
            dict(tenant_statuses) if tenant_statuses is not None else {}
        )

    async def get_user_by_email(self, normalized_email: str) -> UserRecord | None:
        for user in self.users.values():
            if user.email.lower() == normalized_email:
                return user
        return None

    async def get_user_by_id(self, user_id: UUID) -> UserRecord | None:
        return self.users.get(user_id)

    async def list_memberships_for_user(
        self, user_id: UUID
    ) -> Sequence[tuple[MembershipRecord, TenantStatus]]:
        matched = [m for m in self.memberships.values() if m.user_id == user_id]
        matched.sort(key=lambda m: str(m.membership_id))
        result: list[tuple[MembershipRecord, TenantStatus]] = []
        for m in matched:
            ts = self.tenant_statuses.get(m.tenant_id, TenantStatus.SUSPENDED)
            result.append((m, ts))
        return result

    async def get_membership_by_id(self, membership_id: UUID) -> MembershipRecord | None:
        return self.memberships.get(membership_id)

    async def get_tenant_status(self, tenant_id: UUID) -> TenantStatus | None:
        return self.tenant_statuses.get(tenant_id)

    async def get_roles_for_tenant(
        self, tenant_id: UUID, role_ids: Sequence[UUID]
    ) -> Sequence[RoleRecord]:
        id_set = set(role_ids)
        matched = [
            r
            for r in self.roles.values()
            if r.role_id in id_set and (r.tenant_id is None or r.tenant_id == tenant_id)
        ]
        matched.sort(key=lambda r: r.name)
        return matched

    async def update_last_login(self, user_id: UUID, login_at: datetime) -> None:
        user = self.users.get(user_id)
        if user is not None:
            self.users[user_id] = user.model_copy(update={"last_login_at": ensure_utc(login_at)})

    async def bump_membership_auth_version(self, membership_id: UUID) -> int:
        membership = self.memberships.get(membership_id)
        if membership is None:
            raise UnauthenticatedError("Session membership no longer exists.")
        next_version = membership.auth_version + 1
        self.memberships[membership_id] = membership.model_copy(
            update={"auth_version": next_version}
        )
        return next_version

    async def bump_user_auth_version(self, user_id: UUID) -> int:
        user = self.users.get(user_id)
        if user is None:
            raise UnauthenticatedError("User no longer exists.")
        next_version = user.auth_version + 1
        self.users[user_id] = user.model_copy(update={"auth_version": next_version})
        return next_version


def _build_principal(
    *,
    user: UserRecord,
    membership: MembershipRecord,
    roles: Sequence[RoleRecord],
    session_jti: str,
    mfa_required: bool,
) -> AdminPrincipal:
    role_names = tuple(sorted({r.name for r in roles}))
    perms = frozenset(p for r in roles for p in r.permissions)
    return AdminPrincipal(
        user_id=user.user_id,
        email=user.email,
        display_name=user.display_name,
        tenant_id=membership.tenant_id,
        membership_id=membership.membership_id,
        roles=role_names,
        permissions=perms,
        location_scope=LocationScope.from_jsonb(membership.location_scope),
        user_auth_version=user.auth_version,
        membership_auth_version=membership.auth_version,
        session_jti=session_jti,
        mfa_required=mfa_required,
    )


class AuthService:
    """Server-authoritative login, session validation, revocation, MFA, and logout service."""

    def __init__(
        self,
        repository: AuthRepository,
        *,
        app_signing_key: str,
        csrf_signing_key: str,
        auth_config: AuthConfig,
        rate_limiter: LoginRateLimiter,
        pii_cipher: AesGcmCipher | None = None,
        audit_writer: AuditWriter | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._repo = repository
        self._app_signing_key = app_signing_key
        self._csrf_signing_key = csrf_signing_key
        self._auth_config = auth_config
        self._rate_limiter = rate_limiter
        self._pii_cipher = pii_cipher
        self._audit = audit_writer
        self._clock = clock

    async def _write_audit(
        self,
        *,
        actor_id: str,
        action: str,
        outcome: AuditOutcome,
        tenant_id: UUID | None = None,
        resource_id: str | None = None,
        detail: Mapping[str, Any] | None = None,
        correlation_id: str | None = None,
        occurred_at: datetime | None = None,
    ) -> None:
        if self._audit is None:
            return
        await self._audit.log(
            tenant_id=tenant_id,
            actor_id=actor_id,
            action=action,
            resource_type="auth_session",
            resource_id=resource_id,
            outcome=outcome,
            detail=detail or {},
            correlation_id=correlation_id,
            occurred_at=occurred_at,
        )

    async def login(
        self,
        *,
        email: str,
        password: str,
        client_ip: str,
        totp_code: str | None = None,
        correlation_id: str | None = None,
    ) -> LoginResult:
        """Authenticate an admin user and issue signed session + CSRF double-submit values."""
        now = ensure_utc(self._clock())
        normalized_email = email.strip().lower()

        allowed, retry_after = self._rate_limiter.check_and_record(client_ip, normalized_email)
        if not allowed:
            await self._write_audit(
                actor_id="anonymous",
                action="auth.login",
                outcome=AuditOutcome.DENIED,
                detail={"reason": "rate_limit"},
                correlation_id=correlation_id,
                occurred_at=now,
            )
            raise LoginRateLimitError(retry_after_seconds=retry_after)

        user = await self._repo.get_user_by_email(normalized_email) if normalized_email else None
        if user is None:
            # Equalize timing against non-existent accounts (anti-enumeration).
            verify_password(password, get_dummy_password_hash())
            await self._write_audit(
                actor_id="anonymous",
                action="auth.login",
                outcome=AuditOutcome.DENIED,
                detail={"reason": "invalid_credentials"},
                correlation_id=correlation_id,
                occurred_at=now,
            )
            raise UnauthenticatedError(_GENERIC_LOGIN_FAILURE)

        password_ok = verify_password(password, user.password_hash)
        if not password_ok or user.status != UserStatus.ACTIVE:
            await self._write_audit(
                actor_id=str(user.user_id),
                action="auth.login",
                outcome=AuditOutcome.DENIED,
                detail={"reason": "invalid_credentials"},
                correlation_id=correlation_id,
                occurred_at=now,
            )
            raise UnauthenticatedError(_GENERIC_LOGIN_FAILURE)

        memberships = await self._repo.list_memberships_for_user(user.user_id)
        chosen_membership: MembershipRecord | None = None
        chosen_roles: Sequence[RoleRecord] = ()
        for membership, tenant_status in memberships:
            if membership.status != MembershipStatus.ACTIVE or tenant_status != TenantStatus.ACTIVE:
                continue
            roles = await self._repo.get_roles_for_tenant(membership.tenant_id, membership.role_ids)
            if roles:
                chosen_membership = membership
                chosen_roles = roles
                break

        if chosen_membership is None:
            await self._write_audit(
                actor_id=str(user.user_id),
                action="auth.login",
                outcome=AuditOutcome.DENIED,
                detail={"reason": "invalid_credentials"},
                correlation_id=correlation_id,
                occurred_at=now,
            )
            raise UnauthenticatedError(_GENERIC_LOGIN_FAILURE)

        mfa_required = self._auth_config.mfa_enabled
        if mfa_required:
            if not user.mfa_enabled or not user.mfa_secret_enc or self._pii_cipher is None:
                await self._write_audit(
                    tenant_id=chosen_membership.tenant_id,
                    actor_id=str(user.user_id),
                    action="auth.login",
                    outcome=AuditOutcome.DENIED,
                    detail={"reason": "mfa_not_enrolled"},
                    correlation_id=correlation_id,
                    occurred_at=now,
                )
                raise ForbiddenError("MFA enrollment is required.")
            try:
                totp_key = self._pii_cipher.decrypt(
                    user.mfa_secret_enc,
                    associated_data=f"mfa:{user.user_id}".encode("ascii"),
                )
            except CryptoError as exc:
                await self._write_audit(
                    tenant_id=chosen_membership.tenant_id,
                    actor_id=str(user.user_id),
                    action="auth.login",
                    outcome=AuditOutcome.FAILED,
                    detail={"reason": "mfa_decrypt_error"},
                    correlation_id=correlation_id,
                    occurred_at=now,
                )
                raise UnauthenticatedError(_GENERIC_LOGIN_FAILURE) from exc
            if not verify_totp_code(totp_key, totp_code, now=now):
                await self._write_audit(
                    tenant_id=chosen_membership.tenant_id,
                    actor_id=str(user.user_id),
                    action="auth.login",
                    outcome=AuditOutcome.DENIED,
                    detail={"reason": "invalid_mfa"},
                    correlation_id=correlation_id,
                    occurred_at=now,
                )
                raise UnauthenticatedError(_GENERIC_LOGIN_FAILURE)

        await self._repo.update_last_login(user.user_id, now)

        session_jti = secrets.token_urlsafe(16)
        issued_at = int(now.timestamp())
        expires_at = issued_at + self._auth_config.session_ttl_seconds
        claims = SessionTokenClaims(
            user_id=user.user_id,
            tenant_id=chosen_membership.tenant_id,
            membership_id=chosen_membership.membership_id,
            user_auth_version=user.auth_version,
            membership_auth_version=chosen_membership.auth_version,
            issued_at=issued_at,
            expires_at=expires_at,
            jti=session_jti,
        )
        session_value = create_session_token(claims, self._app_signing_key)
        csrf_value = create_admin_csrf_token(
            session_jti=session_jti,
            user_id=user.user_id,
            tenant_id=chosen_membership.tenant_id,
            csrf_signing_key=self._csrf_signing_key,
        )
        principal = _build_principal(
            user=user,
            membership=chosen_membership,
            roles=chosen_roles,
            session_jti=session_jti,
            mfa_required=mfa_required,
        )

        await self._write_audit(
            tenant_id=principal.tenant_id,
            actor_id=str(user.user_id),
            action="auth.login",
            outcome=AuditOutcome.SUCCESS,
            resource_id=session_jti,
            detail={"mfa_required": mfa_required, "roles": list(principal.roles)},
            correlation_id=correlation_id,
            occurred_at=now,
        )
        return LoginResult(
            principal=principal,
            session_value=session_value,
            csrf_value=csrf_value,
            max_age_seconds=self._auth_config.session_ttl_seconds,
        )

    async def authenticate_session(self, raw_session_value: str | None) -> AdminPrincipal:
        """Validate signed cookie plus live DB ``auth_version`` and status (Fail-Closed)."""
        now = ensure_utc(self._clock())
        claims = verify_session_token(
            raw_session_value,
            self._app_signing_key,
            now=int(now.timestamp()),
        )
        if claims is None:
            raise UnauthenticatedError("Authentication required.")

        user = await self._repo.get_user_by_id(claims.user_id)
        membership = await self._repo.get_membership_by_id(claims.membership_id)
        if (
            user is None
            or membership is None
            or membership.user_id != user.user_id
            or membership.tenant_id != claims.tenant_id
        ):
            raise UnauthenticatedError("Authentication required.")

        if (
            user.auth_version != claims.user_auth_version
            or membership.auth_version != claims.membership_auth_version
        ):
            raise UnauthenticatedError("Session has been revoked.")

        tenant_status = await self._repo.get_tenant_status(membership.tenant_id)
        if (
            user.status != UserStatus.ACTIVE
            or membership.status != MembershipStatus.ACTIVE
            or tenant_status != TenantStatus.ACTIVE
        ):
            raise ForbiddenError("Account or membership is inactive.")

        roles = await self._repo.get_roles_for_tenant(membership.tenant_id, membership.role_ids)
        if not roles:
            raise ForbiddenError("No authorized roles assigned.")

        return _build_principal(
            user=user,
            membership=membership,
            roles=roles,
            session_jti=claims.jti,
            mfa_required=self._auth_config.mfa_enabled,
        )

    async def logout(
        self,
        principal: AdminPrincipal,
        *,
        correlation_id: str | None = None,
    ) -> None:
        """Immediately revoke current session server-side by bumping membership auth_version."""
        now = ensure_utc(self._clock())
        await self._repo.bump_membership_auth_version(principal.membership_id)
        await self._write_audit(
            tenant_id=principal.tenant_id,
            actor_id=str(principal.user_id),
            action="auth.logout",
            outcome=AuditOutcome.SUCCESS,
            resource_id=principal.session_jti,
            detail={},
            correlation_id=correlation_id,
            occurred_at=now,
        )


__all__ = [
    "AuditWriter",
    "AuthRepository",
    "AuthService",
    "InMemoryAuthRepository",
    "LoginRateLimitError",
    "LoginResult",
    "MembershipRecord",
    "RoleRecord",
    "SqlAlchemyAuthRepository",
    "UserRecord",
]
