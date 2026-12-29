"""Health and readiness probes (/healthz, /readyz) without internal detail leakage."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from swm.api.deps import AppRuntime, get_runtime
from swm.core.errors import FailClosedError
from swm.db.session import check_db_connection

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Minimal liveness/readiness response schema (SDD §5.1)."""

    model_config = ConfigDict(frozen=True)

    status: str


@router.get("/healthz", response_model=HealthResponse, summary="Liveness probe")
async def healthz() -> HealthResponse:
    """Return 200 when the backend process is running."""
    return HealthResponse(status="ok")


@router.get("/readyz", response_model=HealthResponse, summary="Readiness probe")
async def readyz(
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
) -> HealthResponse:
    """Return 200 iff database connectivity succeeds; otherwise Fail-Closed 503."""
    if runtime.db_health_check is not None:
        is_ready = await runtime.db_health_check()
    elif runtime.engine is not None:
        is_ready = await check_db_connection(runtime.engine)
    else:
        is_ready = False

    if not is_ready:
        raise FailClosedError("Service not ready.")
    return HealthResponse(status="ready")


__all__ = ["HealthResponse", "router"]
