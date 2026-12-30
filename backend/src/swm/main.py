"""FastAPI application factory, lifespan DB pool, middleware, and router wiring (CP1-13)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from swm.adapters.registry import AdapterRegistry
from swm.api.deps import (
    AaaIngestProvider,
    AaaTenantResolver,
    AppRuntime,
    AttemptLookupProvider,
    DbHealthCheck,
    EventIngestProvider,
    PortalServiceProvider,
    build_adapter_registry,
    create_portal_templates,
    resolve_internal_aaa_token,
    resolve_portal_rate_limit,
)
from swm.api.errors import register_exception_handlers
from swm.api.health import router as health_router
from swm.api.internal_aaa import router as internal_aaa_router
from swm.api.middleware import PortalRateLimitMiddleware, RequestContextAndSecurityMiddleware
from swm.api.portal import router as portal_router
from swm.api.v1.admin_audit import router as admin_audit_router
from swm.api.v1.admin_campaigns import router as admin_campaigns_router
from swm.api.v1.admin_nms import router as admin_nms_router
from swm.api.v1.auth import router as auth_router
from swm.config import Settings, get_settings
from swm.core.logging import configure_logging
from swm.db.session import create_async_engine_from_settings, create_session_factory

_STATIC_PORTAL_DIR = Path(__file__).resolve().parent / "static" / "portal"
_CACHED_APP: FastAPI | None = None


def create_app(
    settings: Settings | None = None,
    *,
    adapter_registry: AdapterRegistry | None = None,
    internal_aaa_token: str | None = None,
    portal_rate_limit_per_min: int | None = None,
    manage_db_lifecycle: bool = True,
    db_health_check: DbHealthCheck | None = None,
    portal_service_provider: PortalServiceProvider | None = None,
    aaa_ingest_provider: AaaIngestProvider | None = None,
    event_ingest_provider: EventIngestProvider | None = None,
    attempt_lookup_provider: AttemptLookupProvider | None = None,
    aaa_tenant_resolver: AaaTenantResolver | None = None,
) -> FastAPI:
    """Create and wire the FastAPI Modular Monolith application (SDD §5.1, §5.4)."""
    resolved_settings = settings or get_settings()
    configure_logging(
        level=resolved_settings.log_level,
        service_name=resolved_settings.service_name,
    )

    registry = adapter_registry or build_adapter_registry(resolved_settings)
    registry.assert_environment_policy()

    resolved_aaa_token = resolve_internal_aaa_token(
        resolved_settings,
        explicit_token=internal_aaa_token,
    )
    rate_limit = resolve_portal_rate_limit(explicit_limit=portal_rate_limit_per_min)

    runtime = AppRuntime(
        settings=resolved_settings,
        adapter_registry=registry,
        templates=create_portal_templates(),
        internal_aaa_token=resolved_aaa_token,
        portal_rate_limit_per_min=rate_limit,
        db_health_check=db_health_check,
        portal_service_provider=portal_service_provider,
        aaa_ingest_provider=aaa_ingest_provider,
        event_ingest_provider=event_ingest_provider,
        attempt_lookup_provider=attempt_lookup_provider,
        aaa_tenant_resolver=aaa_tenant_resolver,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if manage_db_lifecycle:
            engine = create_async_engine_from_settings(resolved_settings)
            runtime.engine = engine
            runtime.session_factory = create_session_factory(engine)
            try:
                yield
            finally:
                await engine.dispose()
                runtime.engine = None
                runtime.session_factory = None
        else:
            yield

    app = FastAPI(
        title="CTIN Smart WiFi Marketing API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.runtime = runtime

    register_exception_handlers(app)

    # Registration order: last added runs outermost.
    app.add_middleware(PortalRateLimitMiddleware, limit_per_min=rate_limit)
    app.add_middleware(RequestContextAndSecurityMiddleware)

    app.mount(
        "/static/portal",
        StaticFiles(directory=str(_STATIC_PORTAL_DIR)),
        name="static-portal",
    )

    app.include_router(health_router)
    app.include_router(portal_router)
    app.include_router(internal_aaa_router)
    app.include_router(auth_router)
    app.include_router(admin_nms_router)
    app.include_router(admin_campaigns_router)
    app.include_router(admin_audit_router)

    return app


def __getattr__(name: str) -> Any:
    """Lazily instantiate ``app`` for ``uvicorn swm.main:app`` without breaking test imports."""
    global _CACHED_APP
    if name == "app":
        if _CACHED_APP is None:
            _CACHED_APP = create_app()
        return _CACHED_APP
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["create_app"]
