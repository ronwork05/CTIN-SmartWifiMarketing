"""Authentication configuration and locked Batch 1 cookie/CSRF constants (CP2-01)."""

from __future__ import annotations

import os
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field

from swm.config import Settings

ADMIN_SESSION_COOKIE_NAME = "swm_admin_session"
ADMIN_CSRF_COOKIE_NAME = "swm_admin_csrf"
ADMIN_CSRF_HEADER_NAME = "X-CSRF-Token"

DEFAULT_ADMIN_SESSION_TTL_SECONDS = 28_800
DEFAULT_ADMIN_LOGIN_RATE_LIMIT_PER_MIN = 5
DEFAULT_ADMIN_LOGIN_IP_RATE_LIMIT_PER_MIN = 20
DEFAULT_ADMIN_LOGIN_WINDOW_SECONDS = 60.0

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})


def _parse_bool(raw: str, *, name: str) -> bool:
    lowered = raw.strip().lower()
    if lowered in _TRUTHY:
        return True
    if lowered in _FALSY:
        return False
    raise ValueError(f"Invalid boolean value for {name}: {raw!r}")


class AuthConfig(BaseModel):
    """Immutable runtime settings for Admin Auth, cookies, CSRF, MFA, and login limits."""

    model_config = ConfigDict(frozen=True)

    session_ttl_seconds: int = Field(default=DEFAULT_ADMIN_SESSION_TTL_SECONDS, ge=300, le=86400)
    mfa_enabled: bool = False
    cookie_secure: bool = True
    login_rate_limit_per_min: int = Field(default=DEFAULT_ADMIN_LOGIN_RATE_LIMIT_PER_MIN, ge=1)
    login_ip_rate_limit_per_min: int = Field(
        default=DEFAULT_ADMIN_LOGIN_IP_RATE_LIMIT_PER_MIN, ge=1
    )
    login_rate_limit_window_seconds: float = Field(
        default=DEFAULT_ADMIN_LOGIN_WINDOW_SECONDS, gt=0.0
    )


def resolve_auth_config(
    settings: Settings,
    *,
    environ: Mapping[str, str] | None = None,
) -> AuthConfig:
    """Resolve ``AuthConfig`` from ``SWM_ADMIN_*`` env vars with Fail-Closed cookie posture."""
    source = os.environ if environ is None else environ

    raw_ttl = source.get("SWM_ADMIN_SESSION_TTL_SECONDS")
    ttl_seconds = (
        int(raw_ttl.strip())
        if raw_ttl is not None and raw_ttl.strip()
        else DEFAULT_ADMIN_SESSION_TTL_SECONDS
    )

    raw_mfa = source.get("SWM_ADMIN_MFA_ENABLED")
    mfa_enabled = (
        _parse_bool(raw_mfa, name="SWM_ADMIN_MFA_ENABLED")
        if raw_mfa is not None and raw_mfa.strip()
        else False
    )

    raw_secure = source.get("SWM_ADMIN_COOKIE_SECURE")
    if raw_secure is not None and raw_secure.strip():
        cookie_secure = _parse_bool(raw_secure, name="SWM_ADMIN_COOKIE_SECURE")
        if not cookie_secure and not settings.is_dev_like:
            raise ValueError("SWM_ADMIN_COOKIE_SECURE cannot be false outside dev/ci environments.")
    else:
        cookie_secure = True

    raw_acct_limit = source.get("SWM_ADMIN_LOGIN_RATE_LIMIT_PER_MIN")
    acct_limit = (
        int(raw_acct_limit.strip())
        if raw_acct_limit is not None and raw_acct_limit.strip()
        else DEFAULT_ADMIN_LOGIN_RATE_LIMIT_PER_MIN
    )

    raw_ip_limit = source.get("SWM_ADMIN_LOGIN_IP_RATE_LIMIT_PER_MIN")
    ip_limit = (
        int(raw_ip_limit.strip())
        if raw_ip_limit is not None and raw_ip_limit.strip()
        else DEFAULT_ADMIN_LOGIN_IP_RATE_LIMIT_PER_MIN
    )

    raw_window = source.get("SWM_ADMIN_LOGIN_RATE_LIMIT_WINDOW_SECONDS")
    window_seconds = (
        float(raw_window.strip())
        if raw_window is not None and raw_window.strip()
        else DEFAULT_ADMIN_LOGIN_WINDOW_SECONDS
    )

    return AuthConfig(
        session_ttl_seconds=ttl_seconds,
        mfa_enabled=mfa_enabled,
        cookie_secure=cookie_secure,
        login_rate_limit_per_min=acct_limit,
        login_ip_rate_limit_per_min=ip_limit,
        login_rate_limit_window_seconds=window_seconds,
    )


__all__ = [
    "ADMIN_CSRF_COOKIE_NAME",
    "ADMIN_CSRF_HEADER_NAME",
    "ADMIN_SESSION_COOKIE_NAME",
    "DEFAULT_ADMIN_LOGIN_IP_RATE_LIMIT_PER_MIN",
    "DEFAULT_ADMIN_LOGIN_RATE_LIMIT_PER_MIN",
    "DEFAULT_ADMIN_LOGIN_WINDOW_SECONDS",
    "DEFAULT_ADMIN_SESSION_TTL_SECONDS",
    "AuthConfig",
    "resolve_auth_config",
]
