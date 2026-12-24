"""Structured UTC JSON logging with request/correlation IDs and PII/secret redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from collections.abc import Mapping
from contextvars import ContextVar, Token
from datetime import datetime
from typing import Any, TextIO

from swm.core.time import to_iso_utc, utc_now

request_id_var: ContextVar[str | None] = ContextVar("swm_request_id", default=None)
correlation_id_var: ContextVar[str | None] = ContextVar("swm_correlation_id", default=None)

_REDACTED_SECRET = "[REDACTED]"  # noqa: S105
_REDACTED_EMAIL = "[REDACTED_EMAIL]"
_REDACTED_MAC = "[REDACTED_MAC]"
_REDACTED_PHONE = "[REDACTED_PHONE]"

# Keys that store salted hashes or correlation metadata and must remain readable in logs.
_SAFE_KEY_NAMES = frozenset(
    {
        "client_mac_hash",
        "ap_mac_hash",
        "token_hash",
        "identifier_hash",
        "code_hash",
        "document_hash",
        "mac_hash_key_ref",
        "request_id",
        "correlation_id",
        "attempt_id",
        "session_id",
        "tenant_id",
        "location_id",
        "ap_id",
    }
)

_SENSITIVE_KEY_SUBSTRINGS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "shared_secret",
    "encryption_key",
    "private_key",
    "client_mac",
    "ap_mac",
    "mac_address",
    "phone",
    "mobile",
    "email",
    "full_name",
    "contact",
)

_BEARER_RE = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_KV_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|secret|shared_secret|token|api_key|apikey|authorization|cookie|"
    r"mac|phone|mobile|email)\b(\s*[=:]\s*)([^\s,;\"'&]+)"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_MAC_RE = re.compile(
    r"\b(?:[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}|[0-9A-Fa-f]{4}(?:\.[0-9A-Fa-f]{4}){2})\b"
)
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?84|0)(?:[\s.-]?\d){8,10}(?!\w)")

_STANDARD_RECORD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys())


def bind_log_context(
    *,
    request_id: str | None = None,
    correlation_id: str | None = None,
) -> tuple[Token[str | None] | None, Token[str | None] | None]:
    """Bind request_id and/or correlation_id into async/thread contextvars."""
    req_token = request_id_var.set(request_id) if request_id is not None else None
    corr_token = correlation_id_var.set(correlation_id) if correlation_id is not None else None
    return req_token, corr_token


def reset_log_context(
    tokens: tuple[Token[str | None] | None, Token[str | None] | None],
) -> None:
    """Reset previously bound contextvars tokens."""
    req_token, corr_token = tokens
    if req_token is not None:
        request_id_var.reset(req_token)
    if corr_token is not None:
        correlation_id_var.reset(corr_token)


def get_request_id() -> str | None:
    """Return active request_id from context."""
    return request_id_var.get()


def get_correlation_id() -> str | None:
    """Return active correlation_id from context."""
    return correlation_id_var.get()


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in _SAFE_KEY_NAMES:
        return False
    if lowered in {"mac", "ip", "client_ip"}:
        return True
    return any(part in lowered for part in _SENSITIVE_KEY_SUBSTRINGS)


def redact_text(text: str) -> str:
    """Scrub secrets, tokens, emails, MAC addresses, and phone numbers from text."""
    scrubbed = _BEARER_RE.sub(lambda m: f"{m.group(1)} {_REDACTED_SECRET}", text)
    scrubbed = _JWT_RE.sub(_REDACTED_SECRET, scrubbed)
    scrubbed = _KV_SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{_REDACTED_SECRET}", scrubbed)
    scrubbed = _EMAIL_RE.sub(_REDACTED_EMAIL, scrubbed)
    scrubbed = _MAC_RE.sub(_REDACTED_MAC, scrubbed)
    scrubbed = _PHONE_RE.sub(_REDACTED_PHONE, scrubbed)
    return scrubbed


def redact_value(value: Any, *, key_hint: str | None = None) -> Any:
    """Recursively redact sensitive keys and string values in structured data."""
    if key_hint is not None and _is_sensitive_key(key_hint):
        return _REDACTED_SECRET
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {str(k): redact_value(v, key_hint=str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [redact_value(item) for item in value]
    if isinstance(value, int | float | bool) or value is None:
        return value
    return redact_text(str(value))


class RedactionFilter(logging.Filter):
    """Logging filter that ensures correlation context and redacts record fields."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id") or getattr(record, "request_id", None) is None:
            record.request_id = get_request_id()
        if not hasattr(record, "correlation_id") or getattr(record, "correlation_id", None) is None:
            record.correlation_id = get_correlation_id()
        return True


class UtcJsonFormatter(logging.Formatter):
    """Emit single-line JSON log records with UTC timestamps and redacted fields."""

    def __init__(self, service_name: str = "swm-backend") -> None:
        super().__init__()
        self._service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        created_utc = datetime.fromtimestamp(record.created, tz=utc_now().tzinfo)
        message_text = redact_text(record.getMessage())

        extras: dict[str, Any] = {}
        for attr, val in record.__dict__.items():
            if attr in _STANDARD_RECORD_ATTRS or attr in {"request_id", "correlation_id"}:
                continue
            if attr.startswith("_"):
                continue
            extras[attr] = redact_value(val, key_hint=attr)

        payload: dict[str, Any] = {
            "timestamp": to_iso_utc(created_utc),
            "level": record.levelname,
            "logger": record.name,
            "service": self._service_name,
            "request_id": getattr(record, "request_id", None) or get_request_id(),
            "correlation_id": getattr(record, "correlation_id", None) or get_correlation_id(),
            "message": message_text,
        }
        if extras:
            payload["extra"] = extras
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_logging(
    *,
    level: str = "INFO",
    service_name: str = "swm-backend",
    stream: TextIO | None = None,
) -> logging.Logger:
    """Configure root 'swm' logger with UTC JSON formatting and PII/secret redaction."""
    logger = logging.getLogger("swm")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False
    logger.handlers.clear()

    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(UtcJsonFormatter(service_name=service_name))
    handler.addFilter(RedactionFilter())
    logger.addHandler(handler)
    return logger
