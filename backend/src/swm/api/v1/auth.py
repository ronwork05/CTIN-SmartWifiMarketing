"""Admin Auth & RBAC API endpoints (CP2-01, cp2-execution-plan.md §2.0).

Locked contract:
- ``POST /api/v1/auth/login``
- ``POST /api/v1/auth/logout``
- ``GET /api/v1/auth/me``
- Session cookie ``swm_admin_session`` (HttpOnly; Secure; SameSite=Strict; host-only)
- CSRF cookie ``swm_admin_csrf`` (HttpOnly=false; Secure; SameSite=Strict; host-only)
- Header: ``X-CSRF-Token`` verified in constant time via ``hmac.compare_digest``
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from swm.api.deps import AppRuntime, get_db_session, get_runtime
from swm.api.errors import resolve_request_correlation_id
from swm.core.auth import (
    AuthService,
    LoginRateLimitError,
    SqlAlchemyAuthRepository,
)
from swm.core.auth_config import (
    ADMIN_CSRF_COOKIE_NAME,
    ADMIN_CSRF_HEADER_NAME,
    ADMIN_SESSION_COOKIE_NAME,
    AuthConfig,
    resolve_auth_config,
)
from swm.core.auth_ratelimit import LoginRateLimiter
from swm.core.auth_rbac import AdminPrincipal
from swm.core.auth_security import verify_admin_csrf_double_submit
from swm.core.crypto import AesGcmCipher
from swm.core.errors import FailClosedError, ForbiddenError
from swm.db.enums import AdminPermission
from swm.modules.analytics.audit import AuditLogger

router = APIRouter(prefix="/api/v1/auth", tags=["admin-auth"])

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_NO_STORE_HEADER_VALUE = "no-store, no-cache, must-revalidate"


class LoginRequest(BaseModel):
    """Strict login payload (rejects client-supplied tenant_id or unknown fields)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    totp_code: str | None = Field(default=None, max_length=16)


class LocationScopeResponse(BaseModel):
    """Authorized location scope serialized for ``admin-ui``."""

    model_config = ConfigDict(frozen=True)

    all: bool
    location_ids: list[UUID]


class AuthSessionProfile(BaseModel):
    """Authenticated session profile returned by ``login`` and ``me``."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    email: str
    display_name: str
    tenant_id: UUID
    roles: list[str]
    permissions: list[str]
    location_scope: LocationScopeResponse
    mfa_required: bool


def _to_session_profile(principal: AdminPrincipal) -> AuthSessionProfile:
    return AuthSessionProfile(
        user_id=principal.user_id,
        email=principal.email,
        display_name=principal.display_name,
        tenant_id=principal.tenant_id,
        roles=list(principal.roles),
        permissions=sorted(principal.permissions),
        location_scope=LocationScopeResponse(
            all=principal.location_scope.all,
            location_ids=list(principal.location_scope.location_ids),
        ),
        mfa_required=principal.mfa_required,
    )


def _extract_client_ip(request: Request) -> str:
    x_real_ip = request.headers.get("x-real-ip", "").strip()
    if x_real_ip:
        return x_real_ip
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        rightmost = xff.rsplit(",", 1)[-1].strip()
        if rightmost:
            return rightmost
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


def _get_auth_config(request: Request, runtime: AppRuntime) -> AuthConfig:
    cached = getattr(request.app.state, "auth_config", None)
    if isinstance(cached, AuthConfig):
        return cached
    resolved = resolve_auth_config(runtime.settings)
    request.app.state.auth_config = resolved
    return resolved


def _get_login_rate_limiter(request: Request, auth_config: AuthConfig) -> LoginRateLimiter:
    cached = getattr(request.app.state, "admin_login_rate_limiter", None)
    if isinstance(cached, LoginRateLimiter):
        return cached
    limiter = LoginRateLimiter(
        account_limit=auth_config.login_rate_limit_per_min,
        ip_limit=auth_config.login_ip_rate_limit_per_min,
        window_seconds=auth_config.login_rate_limit_window_seconds,
    )
    request.app.state.admin_login_rate_limiter = limiter
    return limiter


async def _maybe_await(value: Any) -> Any:
    if isinstance(value, Awaitable):
        return await value
    return value


async def get_auth_service(
    request: Request,
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    session: Annotated[AsyncSession | None, Depends(get_db_session)],
) -> AuthService:
    """Resolve ``AuthService`` (supports ``app.state.auth_service_provider`` in tests)."""
    provider = getattr(request.app.state, "auth_service_provider", None)
    if callable(provider):
        service: AuthService = await _maybe_await(provider())
        return service
    if session is None:
        raise FailClosedError("Database session unavailable under fail-closed policy.")
    auth_config = _get_auth_config(request, runtime)
    limiter = _get_login_rate_limiter(request, auth_config)
    pii_cipher = AesGcmCipher.from_base64_key(
        runtime.settings.pii_encryption_key.get_secret_value(),
        version=runtime.settings.pii_encryption_key_version,
    )
    return AuthService(
        SqlAlchemyAuthRepository(session),
        app_signing_key=runtime.settings.app_secret_key.get_secret_value(),
        csrf_signing_key=runtime.settings.effective_csrf_secret_key.get_secret_value(),
        auth_config=auth_config,
        rate_limiter=limiter,
        pii_cipher=pii_cipher,
        audit_writer=AuditLogger.from_session(session),
    )


async def get_current_admin(
    request: Request,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> AdminPrincipal:
    """Authenticate ``swm_admin_session`` cookie against server-side DB state."""
    raw_session = request.cookies.get(ADMIN_SESSION_COOKIE_NAME)
    return await auth_service.authenticate_session(raw_session)


async def require_admin_csrf(
    request: Request,
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    principal: Annotated[AdminPrincipal, Depends(get_current_admin)],
) -> AdminPrincipal:
    """Verify session-bound CSRF double-submit cookie vs ``X-CSRF-Token`` header."""
    csrf_cookie = request.cookies.get(ADMIN_CSRF_COOKIE_NAME)
    csrf_header = request.headers.get(ADMIN_CSRF_HEADER_NAME)
    ok = verify_admin_csrf_double_submit(
        cookie_value=csrf_cookie,
        header_value=csrf_header,
        session_jti=principal.session_jti,
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        csrf_signing_key=runtime.settings.effective_csrf_secret_key.get_secret_value(),
    )
    if not ok:
        raise ForbiddenError("Invalid or missing CSRF verification header.")
    return principal


def require_permissions(
    *permissions: AdminPermission | str,
    enforce_csrf_on_mutation: bool = True,
) -> Callable[..., Awaitable[AdminPrincipal]]:
    """Build FastAPI dependency enforcing Auth, CSRF (on mutations), and RBAC permissions."""

    async def _dependency(
        request: Request,
        runtime: Annotated[AppRuntime, Depends(get_runtime)],
        principal: Annotated[AdminPrincipal, Depends(get_current_admin)],
    ) -> AdminPrincipal:
        if enforce_csrf_on_mutation and request.method.upper() in _MUTATING_METHODS:
            await require_admin_csrf(request, runtime, principal)
        for permission in permissions:
            principal.assert_permission(permission)
        return principal

    return _dependency


def _set_auth_cookies(
    response: Response,
    *,
    session_value: str,
    csrf_value: str,
    max_age_seconds: int,
    cookie_secure: bool,
) -> None:
    # Host-only cookies: intentionally omit ``domain``.
    response.set_cookie(
        key=ADMIN_SESSION_COOKIE_NAME,
        value=session_value,
        max_age=max_age_seconds,
        path="/",
        secure=cookie_secure,
        httponly=True,
        samesite="strict",
    )
    response.set_cookie(
        key=ADMIN_CSRF_COOKIE_NAME,
        value=csrf_value,
        max_age=max_age_seconds,
        path="/",
        secure=cookie_secure,
        httponly=False,
        samesite="strict",
    )


def _clear_auth_cookies(response: Response, *, cookie_secure: bool) -> None:
    response.set_cookie(
        key=ADMIN_SESSION_COOKIE_NAME,
        value="",
        max_age=0,
        expires=0,
        path="/",
        secure=cookie_secure,
        httponly=True,
        samesite="strict",
    )
    response.set_cookie(
        key=ADMIN_CSRF_COOKIE_NAME,
        value="",
        max_age=0,
        expires=0,
        path="/",
        secure=cookie_secure,
        httponly=False,
        samesite="strict",
    )


@router.post(
    "/login",
    response_model=AuthSessionProfile,
    summary="Authenticate admin user and issue HttpOnly session + CSRF double-submit cookies",
)
async def login(
    request: Request,
    response: Response,
    body: LoginRequest,
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response | AuthSessionProfile:
    """Handle ``POST /api/v1/auth/login`` with rate limiting and generic failure responses."""
    auth_config = _get_auth_config(request, runtime)
    correlation_id = resolve_request_correlation_id(request)
    try:
        result = await auth_service.login(
            email=body.email,
            password=body.password,
            client_ip=_extract_client_ip(request),
            totp_code=body.totp_code,
            correlation_id=correlation_id,
        )
    except LoginRateLimitError as exc:
        return JSONResponse(
            status_code=exc.http_status,
            content=exc.to_dict(correlation_id),
            headers={
                "Retry-After": str(exc.retry_after_seconds),
                "Cache-Control": _NO_STORE_HEADER_VALUE,
            },
        )

    _set_auth_cookies(
        response,
        session_value=result.session_value,
        csrf_value=result.csrf_value,
        max_age_seconds=result.max_age_seconds,
        cookie_secure=auth_config.cookie_secure,
    )
    response.headers["Cache-Control"] = _NO_STORE_HEADER_VALUE
    return _to_session_profile(result.principal)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke admin session server-side and clear auth cookies",
)
async def logout(
    request: Request,
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    principal: Annotated[AdminPrincipal, Depends(require_admin_csrf)],
) -> Response:
    """Handle ``POST /api/v1/auth/logout`` requiring valid session and ``X-CSRF-Token``."""
    auth_config = _get_auth_config(request, runtime)
    correlation_id = resolve_request_correlation_id(request)
    await auth_service.logout(principal, correlation_id=correlation_id)

    empty_response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_auth_cookies(
        empty_response,
        cookie_secure=auth_config.cookie_secure,
    )
    empty_response.headers["Cache-Control"] = _NO_STORE_HEADER_VALUE
    return empty_response


@router.get(
    "/me",
    response_model=AuthSessionProfile,
    summary="Return authoritative server-side session profile",
)
async def get_me(
    response: Response,
    principal: Annotated[AdminPrincipal, Depends(get_current_admin)],
) -> AuthSessionProfile:
    """Handle ``GET /api/v1/auth/me`` (never trusts client-supplied tenant_id)."""
    response.headers["Cache-Control"] = _NO_STORE_HEADER_VALUE
    return _to_session_profile(principal)


__all__ = [
    "AuthSessionProfile",
    "LocationScopeResponse",
    "LoginRequest",
    "get_auth_service",
    "get_current_admin",
    "require_admin_csrf",
    "require_permissions",
    "router",
]
