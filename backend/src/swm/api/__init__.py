"""FastAPI API layer: routers, middleware, dependencies, and error mapping (CP1-13)."""

from __future__ import annotations

from swm.api.deps import (
    AppRuntime,
    build_adapter_registry,
    resolve_internal_aaa_token,
    resolve_portal_rate_limit,
)
from swm.api.errors import register_exception_handlers
from swm.api.health import router as health_router
from swm.api.internal_aaa import router as internal_aaa_router
from swm.api.portal import router as portal_router

__all__ = [
    "AppRuntime",
    "build_adapter_registry",
    "health_router",
    "internal_aaa_router",
    "portal_router",
    "register_exception_handlers",
    "resolve_internal_aaa_token",
    "resolve_portal_rate_limit",
]
