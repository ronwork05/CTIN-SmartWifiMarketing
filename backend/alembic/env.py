"""Alembic environment: async PostgreSQL (asyncpg), UTC sessions, no committed credentials."""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

import swm.db.models  # noqa: F401  (register all tables on Base.metadata)
from swm.db.base import Base
from swm.db.session import normalize_async_database_url

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

_OFFLINE_PLACEHOLDER_URL = "postgresql+asyncpg://offline@localhost:5432/swm"


def _resolve_url(*, offline: bool) -> str:
    url = (
        config.get_main_option("sqlalchemy.url")
        or os.environ.get("ALEMBIC_DATABASE_URL")
        or os.environ.get("SWM_DATABASE_URL")
    )
    if url:
        return normalize_async_database_url(url)
    if offline:
        return _OFFLINE_PLACEHOLDER_URL
    raise RuntimeError(
        "No database URL configured: set ALEMBIC_DATABASE_URL or SWM_DATABASE_URL (Fail-Closed)."
    )


def run_migrations_offline() -> None:
    """Emit SQL to stdout without a DB connection."""
    context.configure(
        url=_resolve_url(offline=True),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def _run_async_migrations() -> None:
    engine = create_async_engine(
        _resolve_url(offline=False),
        poolclass=pool.NullPool,
        connect_args={"server_settings": {"timezone": "UTC"}},
    )
    async with engine.connect() as connection:
        await connection.run_sync(_do_run_migrations)
    await engine.dispose()


def run_migrations_online() -> None:
    """Run migrations on an injected connection, or create an async engine."""
    injected = config.attributes.get("connection")
    if injected is not None:
        _do_run_migrations(injected)
        return
    asyncio.run(_run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
