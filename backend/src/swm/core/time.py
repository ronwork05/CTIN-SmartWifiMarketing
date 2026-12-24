"""UTC-only time helpers and log reconciliation drift checks (NFR-07)."""

from __future__ import annotations

from datetime import UTC, datetime

__all__ = [
    "UTC",
    "ensure_utc",
    "is_within_drift",
    "parse_iso_utc",
    "to_iso_utc",
    "utc_now",
]


def utc_now() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(UTC)


def ensure_utc(dt: datetime) -> datetime:
    """Normalize a timezone-aware datetime to UTC; reject naive datetimes."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Naive datetime is forbidden; timezone-aware UTC datetime required.")
    return dt.astimezone(UTC)


def to_iso_utc(dt: datetime) -> str:
    """Format a timezone-aware datetime as ISO-8601 UTC ending with 'Z'."""
    utc_dt = ensure_utc(dt)
    return utc_dt.isoformat().replace("+00:00", "Z")


def parse_iso_utc(value: str) -> datetime:
    """Parse an ISO-8601 timestamp string and normalize it to UTC."""
    normalized = value.strip()
    if normalized.endswith(("Z", "z")):
        normalized = f"{normalized[:-1]}+00:00"
    parsed = datetime.fromisoformat(normalized)
    return ensure_utc(parsed)


def is_within_drift(
    ts_a: datetime,
    ts_b: datetime,
    max_drift_seconds: float = 5.0,
) -> bool:
    """Return True if two UTC-aware timestamps are within +-max_drift_seconds."""
    if max_drift_seconds < 0:
        raise ValueError("max_drift_seconds must be non-negative.")
    utc_a = ensure_utc(ts_a)
    utc_b = ensure_utc(ts_b)
    return abs((utc_a - utc_b).total_seconds()) <= max_drift_seconds
