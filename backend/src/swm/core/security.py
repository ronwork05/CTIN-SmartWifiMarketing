"""Security utilities: >=128-bit tokens, SHA-256 hashing, CSRF, and PII masking (SDD §6)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets

MIN_TOKEN_BYTES = 16  # 128-bit minimum entropy (SDD §6)
_DEFAULT_TOKEN_BYTES = 32
_CSRF_NONCE_BYTES = 16


def constant_time_equals(left: str, right: str) -> bool:
    """Compare two strings using constant-time equality."""
    return hmac.compare_digest(left.encode(), right.encode())


def generate_attempt_token(num_bytes: int = _DEFAULT_TOKEN_BYTES) -> str:
    """Generate a URL-safe random attempt token with at least 128 bits of entropy."""
    if num_bytes < MIN_TOKEN_BYTES:
        raise ValueError(f"Token entropy must be at least {MIN_TOKEN_BYTES} bytes (128 bits).")
    return secrets.token_urlsafe(num_bytes)


def hash_token(raw_token: str) -> str:
    """Return lowercase SHA-256 hex digest for storing tokens without plaintext."""
    if not raw_token:
        raise ValueError("Token must not be empty.")
    return hashlib.sha256(raw_token.encode()).hexdigest()


def verify_token_hash(raw_token: str, expected_hash: str) -> bool:
    """Verify a raw token against a stored SHA-256 hex digest in constant time."""
    if not raw_token or not expected_hash:
        return False
    actual_hash = hash_token(raw_token)
    return constant_time_equals(actual_hash, expected_hash.lower())


def _sign_csrf_payload(attempt_id: str, nonce: str, secret_key: str) -> str:
    payload = f"{attempt_id}:{nonce}".encode()
    digest = hmac.new(secret_key.encode(), payload, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def generate_csrf_token(attempt_id: str, secret_key: str, nonce: str | None = None) -> str:
    """Create an attempt-bound CSRF token signed with HMAC-SHA256."""
    if not attempt_id or not secret_key:
        raise ValueError("attempt_id and secret_key are required to generate CSRF token.")
    token_nonce = nonce if nonce is not None else secrets.token_urlsafe(_CSRF_NONCE_BYTES)
    if "." in token_nonce or not token_nonce:
        raise ValueError("Invalid CSRF nonce.")
    signature = _sign_csrf_payload(attempt_id, token_nonce, secret_key)
    return f"{token_nonce}.{signature}"


def verify_csrf_token(token: str, attempt_id: str, secret_key: str) -> bool:
    """Verify an attempt-bound CSRF token; Fail-Closed returns False on any mismatch."""
    if not token or not attempt_id or not secret_key:
        return False
    parts = token.split(".")
    if len(parts) != 2:
        return False
    nonce, provided_sig = parts
    if not nonce or not provided_sig:
        return False
    expected_sig = _sign_csrf_payload(attempt_id, nonce, secret_key)
    return constant_time_equals(provided_sig, expected_sig)


def mask_phone(phone: str) -> str:
    """Mask phone number keeping at most prefix and suffix (e.g. '09***123')."""
    cleaned = re.sub(r"[\s().-]+", "", phone.strip())
    if len(cleaned) <= 4:
        return "***"
    if len(cleaned) <= 6:
        return f"{cleaned[:1]}***{cleaned[-2:]}"
    return f"{cleaned[:2]}***{cleaned[-3:]}"


def mask_email(email: str) -> str:
    """Mask email local-part while preserving domain."""
    stripped = email.strip()
    if "@" not in stripped:
        return "***"
    local, domain = stripped.split("@", 1)
    if not local or not domain:
        return "***"
    prefix = local[0]
    return f"{prefix}***@{domain}"


def mask_mac(mac: str) -> str:
    """Mask the last 3 bytes of a MAC address (06 §5.2)."""
    hex_only = re.sub(r"[^0-9A-Fa-f]", "", mac).upper()
    if len(hex_only) != 12:
        return "XX:XX:XX:XX:XX:XX"
    return f"{hex_only[0:2]}:{hex_only[2:4]}:{hex_only[4:6]}:XX:XX:XX"
