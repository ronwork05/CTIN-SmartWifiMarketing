"""PII detection, payload sanitization, and audit masking helpers (INV-4, 05 §4/§5.1, 06 §5.2)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from swm.core.security import mask_email, mask_mac, mask_phone
from swm.core.time import to_iso_utc

_REDACTED_SECRET = "[REDACTED]"  # noqa: S105
_REDACTED_EMAIL = "[REDACTED_EMAIL]"
_REDACTED_MAC = "[REDACTED_MAC]"
_REDACTED_PHONE = "[REDACTED_PHONE]"
_REDACTED_KEY = "[REDACTED_KEY]"
_UUID_PLACEHOLDER = "<UUID>"
_MAX_SCAN_DEPTH = 32

_SAFE_KEY_NAMES: frozenset[str] = frozenset(
    {
        "client_mac_hash",
        "ap_mac_hash",
        "client_ip_hash",
        "token_hash",
        "identifier_hash",
        "code_hash",
        "document_hash",
        "mac_hash_key_ref",
        "tenant_id",
        "location_id",
        "ap_id",
        "attempt_id",
        "session_id",
        "campaign_revision_id",
        "lead_id",
        "event_id",
        "source_event_id",
        "correlation_id",
        "request_id",
    }
)

_PHONE_EXACT_KEYS: frozenset[str] = frozenset({"tel"})
_PHONE_SUBSTRINGS: tuple[str, ...] = (
    "phone",
    "mobile",
    "telephone",
    "msisdn",
    "sdt",
    "so_dien_thoai",
)

_EMAIL_EXACT_KEYS: frozenset[str] = frozenset({"mail"})
_EMAIL_SUBSTRINGS: tuple[str, ...] = ("email", "e_mail")

_MAC_EXACT_KEYS: frozenset[str] = frozenset({"mac"})
_MAC_SUBSTRINGS: tuple[str, ...] = (
    "client_mac",
    "ap_mac",
    "mac_address",
    "bssid",
    "hwaddr",
    "station_mac",
)

_IDENTITY_EXACT_KEYS: frozenset[str] = frozenset({"name"})
_IDENTITY_SUBSTRINGS: tuple[str, ...] = (
    "full_name",
    "fullname",
    "first_name",
    "last_name",
    "display_name",
    "customer_name",
    "guest_name",
    "lead_name",
    "user_name",
    "username",
    "ho_ten",
    "hoten",
    "contact",
    "address",
    "national_id",
    "cccd",
    "cmnd",
    "passport",
    "ssn",
    "tax_id",
    "dob",
    "date_of_birth",
    "birthday",
)

_RAW_IP_EXACT_KEYS: frozenset[str] = frozenset(
    {"ip", "client_ip", "user_ip", "remote_ip", "source_ip", "ip_address"}
)

_SECRET_SUBSTRINGS: tuple[str, ...] = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "shared_secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "auth_header",
    "cookie",
    "private_key",
    "encryption_key",
    "credential",
    "bearer",
    "jwt",
    "session_key",
)

_ALWAYS_FORBIDDEN_FORM_KEYS: frozenset[str] = frozenset({"form_data", "form_fields", "raw_form"})
_CLIENT_FORM_KEYS: frozenset[str] = frozenset(
    {
        "form",
        "form_data",
        "form_fields",
        "raw_form",
        "fields",
        "inputs",
        "answers",
        "submission",
        "submission_fields",
    }
)

_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_VN_PHONE_RE = re.compile(
    r"(?<!\w)(?:"
    r"(?:\(\+?84\)|\+?84)[\s.-]?[1-9](?:[\s.-]?\d){7,9}"
    r"|\(0[1-9]\d{1,2}\)[\s.-]?\d(?:[\s.-]?\d){5,8}"
    r"|0[1-9](?:[\s.-]?\d){7,9}"
    r")(?!\w)"
)
_CLEAN_PHONE_VALUE_RE = re.compile(r"^[\d\s().+-]{5,24}$")
_INTL_PHONE_RE = re.compile(r"(?<!\w)\+[1-9](?:[\s.-]?\d){7,14}(?!\w)")
_DELIMITED_MAC_RE = re.compile(
    r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])"
)
_DOT_MAC_RE = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{4}\.){2}[0-9A-Fa-f]{4}(?![0-9A-Fa-f])")
_BARE_MAC_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{12}(?![0-9A-Fa-f])")
_BEARER_RE = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_KV_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|shared_secret|token|api_key|apikey|authorization|"
    r"cookie|mac|phone|mobile|email)\b(\s*[=:]\s*)([^\s,;\"'&]+)"
)


class PiiFinding(BaseModel):
    """Single PII or sensitive-data policy finding (never embeds raw sensitive values)."""

    model_config = ConfigDict(frozen=True)

    category: str
    path: str
    reason: str


class PiiScanResult(BaseModel):
    """Aggregated result of scanning an analytics payload for PII/secrets."""

    model_config = ConfigDict(frozen=True)

    findings: tuple[PiiFinding, ...] = ()

    @property
    def has_violations(self) -> bool:
        """Return True if one or more policy violations were detected."""
        return len(self.findings) > 0

    @property
    def categories(self) -> tuple[str, ...]:
        """Return deterministic sorted tuple of distinct violation categories."""
        return tuple(sorted({finding.category for finding in self.findings}))


def _classify_key(key: str, *, forbid_form_keys: bool = False) -> str | None:
    lowered = key.strip().lower()
    if not lowered or lowered in _SAFE_KEY_NAMES:
        return None
    if lowered in _ALWAYS_FORBIDDEN_FORM_KEYS or (
        forbid_form_keys and lowered in _CLIENT_FORM_KEYS
    ):
        return "client_form_data"
    if lowered in _PHONE_EXACT_KEYS or any(sub in lowered for sub in _PHONE_SUBSTRINGS):
        return "phone"
    if lowered in _EMAIL_EXACT_KEYS or any(sub in lowered for sub in _EMAIL_SUBSTRINGS):
        return "email"
    if lowered in _MAC_EXACT_KEYS or any(sub in lowered for sub in _MAC_SUBSTRINGS):
        return "mac"
    if lowered in _RAW_IP_EXACT_KEYS or lowered.endswith("_ip"):
        return "raw_ip"
    if any(sub in lowered for sub in _SECRET_SUBSTRINGS):
        return "secret"
    if lowered in _IDENTITY_EXACT_KEYS or any(sub in lowered for sub in _IDENTITY_SUBSTRINGS):
        return "pii_key"
    return None


def _mask_uuids(text: str) -> tuple[str, list[str]]:
    uuids: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        idx = len(uuids)
        uuids.append(match.group(0))
        return f"{_UUID_PLACEHOLDER[:-1]}:{idx}>"

    return _UUID_RE.sub(_replace, text), uuids


def _restore_uuids(text: str, uuids: list[str]) -> str:
    restored = text
    for idx, original in enumerate(uuids):
        restored = restored.replace(f"{_UUID_PLACEHOLDER[:-1]}:{idx}>", original)
    return restored


def _scan_text_for_pii(text: str) -> list[tuple[str, str]]:
    """Return list of (category, generic_reason) detected in free text."""
    hits: list[tuple[str, str]] = []
    if _BEARER_RE.search(text) or _JWT_RE.search(text) or _KV_SECRET_RE.search(text):
        hits.append(("secret", "Sensitive credential or token pattern detected in text."))
    if _EMAIL_RE.search(text):
        hits.append(("email", "Email address pattern detected in text."))

    # Strip full UUIDs before checking bare 12-hex MACs or phone digits so UUID node
    # segments (e.g. 446655440000) never trigger false positives.
    without_uuids, _ = _mask_uuids(text)
    if (
        _DELIMITED_MAC_RE.search(without_uuids)
        or _DOT_MAC_RE.search(without_uuids)
        or _BARE_MAC_RE.search(without_uuids)
    ):
        hits.append(("mac", "Raw MAC address pattern detected in text."))
    if _VN_PHONE_RE.search(without_uuids) or _INTL_PHONE_RE.search(without_uuids):
        hits.append(("phone", "Phone number pattern detected in text."))
    return hits


def _safe_path_segment(key: str) -> str:
    if _scan_text_for_pii(key):
        return _REDACTED_KEY
    return key


def _scan_value(
    value: Any,
    *,
    path: str,
    forbid_form_keys: bool,
    findings: list[PiiFinding],
    depth: int = 0,
) -> None:
    if depth > _MAX_SCAN_DEPTH:
        findings.append(
            PiiFinding(
                category="max_depth_exceeded",
                path=path or "$",
                reason="Payload nesting depth exceeded maximum allowed limit.",
            )
        )
        return

    if isinstance(value, Mapping):
        for raw_key, nested_val in value.items():
            key_str = str(raw_key)
            key_hits = _scan_text_for_pii(key_str)
            safe_seg = _REDACTED_KEY if key_hits else key_str
            child_path = f"{path}.{safe_seg}" if path else safe_seg

            for category, reason in key_hits:
                findings.append(
                    PiiFinding(
                        category=category,
                        path=child_path,
                        reason=f"Key contains sensitive value: {reason}",
                    )
                )

            key_category = _classify_key(key_str, forbid_form_keys=forbid_form_keys)
            if key_category is not None:
                findings.append(
                    PiiFinding(
                        category=key_category,
                        path=child_path,
                        reason=f"Forbidden sensitive key category '{key_category}'.",
                    )
                )

            _scan_value(
                nested_val,
                path=child_path,
                forbid_form_keys=forbid_form_keys,
                findings=findings,
                depth=depth + 1,
            )
        return

    if isinstance(value, list | tuple | set):
        for idx, item in enumerate(value):
            _scan_value(
                item,
                path=f"{path}[{idx}]",
                forbid_form_keys=forbid_form_keys,
                findings=findings,
                depth=depth + 1,
            )
        return

    if isinstance(value, str):
        for category, reason in _scan_text_for_pii(value):
            findings.append(PiiFinding(category=category, path=path or "$", reason=reason))
        return

    if isinstance(value, int | float | bool | UUID | datetime | Enum) or value is None:
        return

    for category, reason in _scan_text_for_pii(str(value)):
        findings.append(PiiFinding(category=category, path=path or "$", reason=reason))


def scan_payload_for_pii(
    payload: Mapping[str, Any],
    *,
    forbid_form_keys: bool = False,
) -> PiiScanResult:
    """Recursively scan an analytics event payload for raw PII, secrets, or form data."""
    findings: list[PiiFinding] = []
    _scan_value(payload, path="", forbid_form_keys=forbid_form_keys, findings=findings)
    return PiiScanResult(findings=tuple(findings))


def _to_json_safe(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _to_json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_to_json_safe(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return to_iso_utc(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, int | float | bool | str) or value is None:
        return value
    return str(value)


def sanitize_json_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return a defensive JSON-serializable deep copy of a validated payload."""
    converted = _to_json_safe(payload)
    if not isinstance(converted, dict):
        raise ValueError("Analytics payload must be a JSON object.")
    return converted


def scrub_free_text(text: str) -> str:
    """Scrub Bearer/Basic tokens, JWTs, k=v secrets, emails, MACs, and phones from text."""
    scrubbed = _BEARER_RE.sub(lambda m: f"{m.group(1)} {_REDACTED_SECRET}", text)
    scrubbed = _JWT_RE.sub(_REDACTED_SECRET, scrubbed)
    scrubbed = _KV_SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{_REDACTED_SECRET}", scrubbed)
    scrubbed = _EMAIL_RE.sub(_REDACTED_EMAIL, scrubbed)

    masked, uuids = _mask_uuids(scrubbed)
    masked = _DELIMITED_MAC_RE.sub(_REDACTED_MAC, masked)
    masked = _DOT_MAC_RE.sub(_REDACTED_MAC, masked)
    masked = _BARE_MAC_RE.sub(_REDACTED_MAC, masked)
    masked = _VN_PHONE_RE.sub(_REDACTED_PHONE, masked)
    masked = _INTL_PHONE_RE.sub(_REDACTED_PHONE, masked)
    return _restore_uuids(masked, uuids)


def _mask_by_key_category(category: str, value: Any) -> Any:
    if category == "phone":
        if isinstance(value, str):
            stripped = value.strip()
            if stripped and _CLEAN_PHONE_VALUE_RE.fullmatch(stripped):
                return mask_phone(stripped)
        return _REDACTED_SECRET
    if category == "email":
        if isinstance(value, str):
            stripped = value.strip()
            if stripped and _EMAIL_RE.fullmatch(stripped):
                return mask_email(stripped)
        return _REDACTED_SECRET
    if category == "mac":
        if isinstance(value, str) and value.strip():
            return mask_mac(value)
        return _REDACTED_MAC
    return _REDACTED_SECRET


def _mask_audit_value(value: Any, *, key_hint: str | None = None) -> Any:
    if key_hint is not None:
        category = _classify_key(key_hint, forbid_form_keys=False)
        if category is not None:
            return _mask_by_key_category(category, value)

    if isinstance(value, Mapping):
        return {
            _safe_path_segment(str(k)): _mask_audit_value(v, key_hint=str(k))
            for k, v in value.items()
        }
    if isinstance(value, list | tuple | set):
        return [_mask_audit_value(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return to_iso_utc(value)
    if isinstance(value, Enum):
        return scrub_free_text(str(value.value))
    if isinstance(value, str):
        return scrub_free_text(value)
    if isinstance(value, int | float | bool) or value is None:
        return value
    return scrub_free_text(str(value))


def mask_audit_detail(detail: Mapping[str, Any]) -> dict[str, Any]:
    """Produce a JSON-safe masked copy of audit detail without mutating the caller's dict."""
    masked = _mask_audit_value(detail)
    if not isinstance(masked, dict):
        raise ValueError("Audit detail must be a JSON object.")
    return masked
