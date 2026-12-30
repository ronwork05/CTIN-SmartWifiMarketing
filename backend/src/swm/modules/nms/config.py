"""NMS runtime configuration (CP2-04, Q3-Default)."""

from __future__ import annotations

import os
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_SESSION_STALE_SECONDS = 960
_MIN_SESSION_STALE_SECONDS = 60
_MAX_SESSION_STALE_SECONDS = 86_400


class NmsConfig(BaseModel):
    """Immutable NMS configuration validated from ``SWM_*`` environment variables."""

    model_config = ConfigDict(frozen=True)

    session_stale_seconds: int = Field(
        default=DEFAULT_SESSION_STALE_SECONDS,
        ge=_MIN_SESSION_STALE_SECONDS,
        le=_MAX_SESSION_STALE_SECONDS,
    )


def resolve_nms_config(environ: Mapping[str, str] | None = None) -> NmsConfig:
    """Resolve ``NmsConfig`` from ``SWM_SESSION_STALE_SECONDS`` (default 960s)."""
    source = os.environ if environ is None else environ
    raw_stale = source.get("SWM_SESSION_STALE_SECONDS")
    if raw_stale is None or not raw_stale.strip():
        return NmsConfig(session_stale_seconds=DEFAULT_SESSION_STALE_SECONDS)
    try:
        stale_seconds = int(raw_stale.strip())
    except ValueError as exc:
        raise ValueError("SWM_SESSION_STALE_SECONDS must be an integer.") from exc
    return NmsConfig(session_stale_seconds=stale_seconds)


__all__ = [
    "DEFAULT_SESSION_STALE_SECONDS",
    "NmsConfig",
    "resolve_nms_config",
]
