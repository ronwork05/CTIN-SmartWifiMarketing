"""FastAPI dependency providers, AppRuntime container, and DB transaction boundaries."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import jinja2
from fastapi import Depends, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from swm.adapters.registry import AdapterRegistry, build_default_registry
from swm.config import Settings, contains_disallowed_secret_marker
from swm.core.errors import FailClosedError, SwmError
from swm.db.models import NetworkSession
from swm.modules.aaa import AccountingIngest
from swm.modules.analytics import EventIngest
from swm.modules.cms import CampaignResolver, SqlAlchemyCampaignRepository
from swm.modules.delivery import (
    PortalAttemptRecord,
    PortalService,
    SqlAlchemyDeliveryRepository,
)
from swm.modules.nms import ApRegistry, SqlAlchemyApRepository

_DEV_INTERNAL_AAA_TOKEN = "dev-only-internal-aaa-token-not-for-production"  # noqa: S105
_MIN_INTERNAL_TOKEN_LEN = 32
_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "portal"

DbHealthCheck = Callable[[], Awaitable[bool]]
PortalServiceProvider = Callable[[], Awaitable[PortalService] | PortalService]
AaaIngestProvider = Callable[[], Awaitable[AccountingIngest] | AccountingIngest]
EventIngestProvider = Callable[[], Awaitable[EventIngest] | EventIngest]
AttemptLookupProvider = Callable[[UUID], Awaitable[PortalAttemptRecord | None]]
AaaTenantResolver = Callable[[Mapping[str, Any]], Awaitable[UUID | None]]


def create_portal_templates() -> Jinja2Templates:
    """Create Jinja2Templates pointed at ``swm/templates/portal`` with autoescape enabled."""
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=jinja2.select_autoescape(
            enabled_extensions=("html", "htm", "xml"),
            default_for_string=True,
            default=True,
        ),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    return Jinja2Templates(env=env)


def build_adapter_registry(settings: Settings) -> AdapterRegistry:
    """Build adapter registry via ``swm.adapters.registry`` (INV-5: zero concrete imports)."""
    return build_default_registry(settings)


def resolve_internal_aaa_token(
    settings: Settings,
    explicit_token: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Resolve and validate ``INTERNAL_AAA_SHARED_TOKEN`` (Fail-Closed outside dev/ci)."""
    source = os.environ if environ is None else environ
    raw = explicit_token if explicit_token is not None else source.get("INTERNAL_AAA_SHARED_TOKEN")
    stripped = raw.strip() if raw is not None else ""

    if not stripped:
        if settings.is_dev_like:
            return _DEV_INTERNAL_AAA_TOKEN
        raise ValueError(
            "Missing required environment variable in non-dev mode: INTERNAL_AAA_SHARED_TOKEN"
        )

    if not settings.is_dev_like and (
        len(stripped) < _MIN_INTERNAL_TOKEN_LEN or contains_disallowed_secret_marker(stripped)
    ):
        raise ValueError(
            f"INTERNAL_AAA_SHARED_TOKEN must be at least {_MIN_INTERNAL_TOKEN_LEN} chars "
            "without placeholder markers."
        )
    return stripped


def resolve_portal_rate_limit(
    explicit_limit: int | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Resolve ``SWM_PORTAL_RATE_LIMIT_PER_MIN`` (default 30; must be >= 1)."""
    if explicit_limit is not None:
        if explicit_limit < 1:
            raise ValueError("SWM_PORTAL_RATE_LIMIT_PER_MIN must be a positive integer.")
        return explicit_limit
    source = os.environ if environ is None else environ
    raw = source.get("SWM_PORTAL_RATE_LIMIT_PER_MIN", "30").strip()
    limit = int(raw)
    if limit < 1:
        raise ValueError("SWM_PORTAL_RATE_LIMIT_PER_MIN must be a positive integer.")
    return limit


@dataclass
class AppRuntime:
    """Application-scoped runtime dependencies attached to ``app.state.runtime``."""

    settings: Settings
    adapter_registry: AdapterRegistry
    templates: Jinja2Templates
    internal_aaa_token: str
    portal_rate_limit_per_min: int = 30
    engine: AsyncEngine | None = None
    session_factory: async_sessionmaker[AsyncSession] | None = None
    db_health_check: DbHealthCheck | None = None
    portal_service_provider: PortalServiceProvider | None = None
    aaa_ingest_provider: AaaIngestProvider | None = None
    event_ingest_provider: EventIngestProvider | None = None
    attempt_lookup_provider: AttemptLookupProvider | None = None
    aaa_tenant_resolver: AaaTenantResolver | None = None


def get_runtime(request: Request) -> AppRuntime:
    """Return initialized ``AppRuntime`` or fail closed."""
    runtime = getattr(request.app.state, "runtime", None)
    if not isinstance(runtime, AppRuntime):
        raise FailClosedError("Application runtime is not initialized.")
    return runtime


async def get_db_session(
    runtime: AppRuntime = Depends(get_runtime),  # noqa: B008
) -> AsyncIterator[AsyncSession | None]:
    """Yield an AsyncSession with Fail-Closed transaction handling.

    Preserves domain ``SwmError`` state transitions (such as ``PortalService.decide()``
    marking an attempt ``ERROR`` and emitting an ``ERROR`` event before raising) by
    committing on ``SwmError`` while rolling back on ``SQLAlchemyError`` or unexpected
    exceptions.
    """
    if runtime.session_factory is None:
        yield None
        return

    async with runtime.session_factory() as session:
        try:
            yield session
            await session.commit()
        except SwmError as swm_exc:
            if swm_exc.rollback_required or any(
                isinstance(obj, NetworkSession) for obj in session.new
            ):
                await session.rollback()
                raise
            try:
                await session.commit()
            except SQLAlchemyError as db_exc:
                await session.rollback()
                raise FailClosedError(
                    "Database operation failed under fail-closed policy."
                ) from db_exc
            raise
        except SQLAlchemyError as exc:
            await session.rollback()
            raise FailClosedError("Database operation failed under fail-closed policy.") from exc
        except Exception:
            await session.rollback()
            raise


async def _maybe_await(value: Any) -> Any:
    if isinstance(value, Awaitable):
        return await value
    return value


async def get_portal_service(
    runtime: AppRuntime = Depends(get_runtime),  # noqa: B008
    session: AsyncSession | None = Depends(get_db_session),  # noqa: B008
) -> PortalService:
    """Build or resolve ``PortalService`` for the current request."""
    if runtime.portal_service_provider is not None:
        service: PortalService = await _maybe_await(runtime.portal_service_provider())
        return service
    if session is None:
        raise FailClosedError("Database session unavailable under fail-closed policy.")
    return PortalService.from_settings(
        runtime.settings,
        repository=SqlAlchemyDeliveryRepository(session),
        adapter_registry=runtime.adapter_registry,
        ap_registry=ApRegistry(SqlAlchemyApRepository(session)),
        campaign_resolver=CampaignResolver(SqlAlchemyCampaignRepository(session)),
        event_ingest=EventIngest.from_session(session),
    )


async def get_event_ingest(
    runtime: AppRuntime = Depends(get_runtime),  # noqa: B008
    session: AsyncSession | None = Depends(get_db_session),  # noqa: B008
) -> EventIngest:
    """Build or resolve ``EventIngest`` for the current request."""
    if runtime.event_ingest_provider is not None:
        ingest: EventIngest = await _maybe_await(runtime.event_ingest_provider())
        return ingest
    if session is None:
        raise FailClosedError("Database session unavailable under fail-closed policy.")
    return EventIngest.from_session(session)


async def get_aaa_ingest(
    runtime: AppRuntime = Depends(get_runtime),  # noqa: B008
    session: AsyncSession | None = Depends(get_db_session),  # noqa: B008
) -> AccountingIngest:
    """Build or resolve ``AccountingIngest`` for the current request."""
    if runtime.aaa_ingest_provider is not None:
        ingest: AccountingIngest = await _maybe_await(runtime.aaa_ingest_provider())
        return ingest
    if session is None:
        raise FailClosedError("Database session unavailable under fail-closed policy.")
    return AccountingIngest.from_session(session, EventIngest.from_session(session))


async def lookup_attempt_by_id(
    attempt_id: UUID,
    *,
    runtime: AppRuntime,
    session: AsyncSession | None,
) -> PortalAttemptRecord | None:
    """Fetch a ``PortalAttemptRecord`` server-side for attempt-token verification."""
    if runtime.attempt_lookup_provider is not None:
        return await runtime.attempt_lookup_provider(attempt_id)
    if session is None:
        raise FailClosedError("Database session unavailable under fail-closed policy.")
    return await SqlAlchemyDeliveryRepository(session).get_attempt(attempt_id)


__all__ = [
    "AaaIngestProvider",
    "AaaTenantResolver",
    "AppRuntime",
    "AttemptLookupProvider",
    "DbHealthCheck",
    "EventIngestProvider",
    "PortalServiceProvider",
    "build_adapter_registry",
    "create_portal_templates",
    "get_aaa_ingest",
    "get_db_session",
    "get_event_ingest",
    "get_portal_service",
    "get_runtime",
    "lookup_attempt_by_id",
    "resolve_internal_aaa_token",
    "resolve_portal_rate_limit",
]
