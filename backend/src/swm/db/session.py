"""Async engine / session factory helpers (PostgreSQL via asyncpg, UTC sessions)."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from swm.config import Settings

_LEGACY_PREFIXES = ("postgresql+psycopg2://", "postgresql+psycopg://", "postgresql://")
_ASYNC_PREFIX = "postgresql+asyncpg://"


def normalize_async_database_url(url: str) -> str:
    """Convert any PostgreSQL URL flavour to the ``postgresql+asyncpg://`` driver."""
    stripped = url.strip()
    if stripped.startswith(_ASYNC_PREFIX):
        return stripped
    for prefix in _LEGACY_PREFIXES:
        if stripped.startswith(prefix):
            return _ASYNC_PREFIX + stripped[len(prefix) :]
    raise ValueError("Unsupported database URL: only PostgreSQL is supported.")


def create_async_engine_from_url(
    database_url: str,
    *,
    echo: bool = False,
    pool_pre_ping: bool = True,
    use_null_pool: bool = False,
) -> AsyncEngine:
    """Create an async engine whose sessions always run with ``timezone = UTC``."""
    if use_null_pool:
        return create_async_engine(
            normalize_async_database_url(database_url),
            echo=echo,
            poolclass=NullPool,
            connect_args={"server_settings": {"timezone": "UTC"}},
        )
    return create_async_engine(
        normalize_async_database_url(database_url),
        echo=echo,
        pool_pre_ping=pool_pre_ping,
        connect_args={"server_settings": {"timezone": "UTC"}},
    )


def create_async_engine_from_settings(settings: Settings, *, echo: bool = False) -> AsyncEngine:
    """Create an async engine from validated application settings."""
    return create_async_engine_from_url(settings.database_url.get_secret_value(), echo=echo)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create the async session factory."""
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def check_db_connection(engine: AsyncEngine) -> bool:
    """Return True when ``SELECT 1`` succeeds, False on any connection error (Fail-Closed)."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        return False
    return True
