"""HTTP middleware for request/correlation IDs, security headers/CSP, and rate limiting."""

from __future__ import annotations

import re
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from swm.core.errors import RateLimitError
from swm.core.logging import bind_log_context, reset_log_context

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SAFE_HTTPS_ORIGIN_RE = re.compile(
    r"^https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


def _sanitize_header_id(raw: str | None) -> str | None:
    if raw is None:
        return None
    stripped = raw.strip()
    if stripped and _SAFE_ID_RE.fullmatch(stripped):
        return stripped
    return None


def _build_csp_header(extra_origin: str | None = None) -> str:
    origins = ["'self'"]
    if extra_origin is not None:
        candidate = extra_origin.strip().lower()
        if _SAFE_HTTPS_ORIGIN_RE.fullmatch(candidate) and candidate not in origins:
            origins.append(candidate)
    form_action = " ".join(origins)
    return (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data:; "
        f"form-action {form_action}; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "object-src 'none'"
    )


class RequestContextAndSecurityMiddleware(BaseHTTPMiddleware):
    """Bind request/correlation IDs into logging context and enforce security headers."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = _sanitize_header_id(request.headers.get("x-request-id")) or str(uuid.uuid4())
        correlation_id = _sanitize_header_id(request.headers.get("x-correlation-id")) or request_id
        request.state.request_id = request_id
        request.state.correlation_id = correlation_id

        tokens = bind_log_context(request_id=request_id, correlation_id=correlation_id)
        try:
            response = await call_next(request)
        finally:
            reset_log_context(tokens)

        extra_origin = getattr(request.state, "csp_form_action_origin", None)
        response.headers["X-Request-ID"] = request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy",
            "geolocation=(), microphone=(), camera=(), payment=()",
        )
        response.headers["Content-Security-Policy"] = _build_csp_header(
            extra_origin if isinstance(extra_origin, str) else None
        )

        path = request.url.path
        if path.startswith("/portal") or path.startswith("/internal"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        elif path.startswith("/static/portal"):
            response.headers.setdefault("Cache-Control", "public, max-age=300")

        return response


class PortalRateLimitMiddleware(BaseHTTPMiddleware):
    """Bounded in-memory per-client-IP sliding-window rate limiter for `/portal*` endpoints."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        limit_per_min: int = 30,
        window_seconds: float = 60.0,
        max_buckets: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit_per_min < 1:
            raise ValueError("limit_per_min must be a positive integer.")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive.")
        if max_buckets < 1:
            raise ValueError("max_buckets must be a positive integer.")
        super().__init__(app)
        self._limit_per_min = limit_per_min
        self._window_seconds = window_seconds
        self._max_buckets = max_buckets
        self._clock = clock
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    @staticmethod
    def _extract_client_key(request: Request) -> str:
        x_real_ip = request.headers.get("x-real-ip", "").strip()
        if x_real_ip:
            return x_real_ip
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            rightmost_hop = xff.rsplit(",", 1)[-1].strip()
            if rightmost_hop:
                return rightmost_hop
        if request.client is not None and request.client.host:
            return request.client.host
        return "unknown"

    def _prune_buckets(self, cutoff: float) -> None:
        stale_keys = [
            key for key, queue in self._buckets.items() if not queue or queue[-1] <= cutoff
        ]
        for key in stale_keys:
            self._buckets.pop(key, None)
        while len(self._buckets) >= self._max_buckets:
            self._buckets.popitem(last=False)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if not request.url.path.startswith("/portal"):
            return await call_next(request)

        now = self._clock()
        cutoff = now - self._window_seconds
        client_key = self._extract_client_key(request)
        bucket = self._buckets.get(client_key)
        if bucket is None:
            if len(self._buckets) >= self._max_buckets:
                self._prune_buckets(cutoff)
            bucket = deque()
            self._buckets[client_key] = bucket
        else:
            self._buckets.move_to_end(client_key)
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

        if len(bucket) >= self._limit_per_min:
            correlation_id = getattr(request.state, "correlation_id", None) or str(uuid.uuid4())
            err = RateLimitError()
            return JSONResponse(
                status_code=err.http_status,
                content=err.to_dict(correlation_id),
                headers={"Retry-After": str(int(self._window_seconds))},
            )

        bucket.append(now)
        return await call_next(request)


__all__ = [
    "PortalRateLimitMiddleware",
    "RequestContextAndSecurityMiddleware",
]
