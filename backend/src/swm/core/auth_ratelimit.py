"""Bounded in-memory sliding-window login rate limiter (per-IP and per-IP+hashed-email)."""

from __future__ import annotations

import hashlib
import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable


class LoginRateLimiter:
    """Track login attempts without retaining raw email addresses in bucket keys."""

    def __init__(
        self,
        *,
        account_limit: int = 5,
        ip_limit: int = 20,
        window_seconds: float = 60.0,
        max_buckets: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if account_limit < 1 or ip_limit < 1:
            raise ValueError("Rate limits must be positive integers.")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive.")
        if max_buckets < 2:
            raise ValueError("max_buckets must be at least 2.")
        self._account_limit = account_limit
        self._ip_limit = ip_limit
        self._window_seconds = window_seconds
        self._max_buckets = max_buckets
        self._clock = clock
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    @staticmethod
    def _acct_key(client_ip: str, normalized_email: str) -> str:
        digest = hashlib.sha256(normalized_email.encode("utf-8")).hexdigest()[:16]
        return f"acct:{client_ip}:{digest}"

    @staticmethod
    def _ip_key(client_ip: str) -> str:
        return f"ip:{client_ip}"

    def _prune_buckets(self, cutoff: float) -> None:
        stale_keys = [
            key for key, queue in self._buckets.items() if not queue or queue[-1] <= cutoff
        ]
        for key in stale_keys:
            self._buckets.pop(key, None)
        while len(self._buckets) >= self._max_buckets:
            self._buckets.popitem(last=False)

    def _get_fresh_bucket(self, key: str, cutoff: float) -> deque[float]:
        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= self._max_buckets:
                self._prune_buckets(cutoff)
            bucket = deque()
            self._buckets[key] = bucket
        else:
            self._buckets.move_to_end(key)
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
        return bucket

    def _retry_after_seconds(self, bucket: deque[float], now: float) -> int:
        if not bucket:
            return max(1, math.ceil(self._window_seconds))
        remaining = self._window_seconds - (now - bucket[0])
        return max(1, math.ceil(remaining))

    def check_and_record(self, client_ip: str, normalized_email: str) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)`` enforcing both IP and account windows."""
        safe_ip = client_ip.strip() or "unknown"
        now = self._clock()
        cutoff = now - self._window_seconds

        ip_bucket = self._get_fresh_bucket(self._ip_key(safe_ip), cutoff)
        acct_bucket = self._get_fresh_bucket(self._acct_key(safe_ip, normalized_email), cutoff)

        if len(ip_bucket) >= self._ip_limit:
            return False, self._retry_after_seconds(ip_bucket, now)
        if len(acct_bucket) >= self._account_limit:
            return False, self._retry_after_seconds(acct_bucket, now)

        ip_bucket.append(now)
        acct_bucket.append(now)
        return True, 0

    def clear(self) -> None:
        """Reset all rate-limit buckets (useful in isolated tests)."""
        self._buckets.clear()


__all__ = ["LoginRateLimiter"]
