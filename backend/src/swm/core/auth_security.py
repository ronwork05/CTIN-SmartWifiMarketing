"""Auth crypto primitives: Argon2id PHC hashing, signed session tokens, CSRF, and TOTP."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import secrets
import struct
from datetime import UTC, datetime
from uuid import UUID

from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from pydantic import BaseModel, ConfigDict, ValidationError

_ARGON2ID_VERSION = 19
_ARGON2ID_DEFAULT_MEMORY_KIB = 65_536
_ARGON2ID_DEFAULT_ITERATIONS = 3
_ARGON2ID_DEFAULT_LANES = 1
_ARGON2ID_DEFAULT_HASH_LEN = 32
_ARGON2ID_DEFAULT_SALT_LEN = 16

_ARGON2ID_MIN_MEMORY_KIB = 8_192
_ARGON2ID_MAX_MEMORY_KIB = 1_048_576
_ARGON2ID_MIN_ITERATIONS = 1
_ARGON2ID_MAX_ITERATIONS = 10
_ARGON2ID_MIN_LANES = 1
_ARGON2ID_MAX_LANES = 8
_ARGON2ID_MIN_SALT_BYTES = 16
_ARGON2ID_MAX_SALT_BYTES = 64
_ARGON2ID_MIN_HASH_BYTES = 16
_ARGON2ID_MAX_HASH_BYTES = 64

_PHC_RE = re.compile(
    r"^\$argon2id\$v=19\$m=(\d+),t=(\d+),p=(\d+)\$([A-Za-z0-9+/]+)\$([A-Za-z0-9+/]+)$"
)

_SESSION_DOMAIN_PREFIX = b"swm-admin-session-v1:"
_CSRF_DOMAIN_PREFIX = "swm-admin-csrf-v1"
_ADMIN_CSRF_NONCE_BYTES = 16

_DUMMY_HASH_CACHE: str | None = None


def _b64_nopad_encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii").rstrip("=")


def _b64_nopad_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.b64decode((data + padding).encode("ascii"), validate=True)


def _urlsafe_b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _urlsafe_b64_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def _parse_argon2id_phc(encoded: str) -> tuple[int, int, int, bytes, bytes] | None:
    if not encoded or len(encoded) > 512:
        return None
    match = _PHC_RE.fullmatch(encoded)
    if match is None:
        return None
    memory_kib = int(match.group(1))
    iterations = int(match.group(2))
    lanes = int(match.group(3))
    if not (_ARGON2ID_MIN_MEMORY_KIB <= memory_kib <= _ARGON2ID_MAX_MEMORY_KIB):
        return None
    if not (_ARGON2ID_MIN_ITERATIONS <= iterations <= _ARGON2ID_MAX_ITERATIONS):
        return None
    if not (_ARGON2ID_MIN_LANES <= lanes <= _ARGON2ID_MAX_LANES):
        return None
    try:
        salt = _b64_nopad_decode(match.group(4))
        expected = _b64_nopad_decode(match.group(5))
    except (binascii.Error, UnicodeEncodeError, ValueError):
        return None
    if not (_ARGON2ID_MIN_SALT_BYTES <= len(salt) <= _ARGON2ID_MAX_SALT_BYTES):
        return None
    if not (_ARGON2ID_MIN_HASH_BYTES <= len(expected) <= _ARGON2ID_MAX_HASH_BYTES):
        return None
    return memory_kib, iterations, lanes, salt, expected


def is_valid_argon2id_phc(encoded: str) -> bool:
    """Return True if ``encoded`` is a syntactically valid, bounded Argon2id PHC string."""
    return _parse_argon2id_phc(encoded) is not None


def hash_password(
    plain: str,
    *,
    memory_cost: int = _ARGON2ID_DEFAULT_MEMORY_KIB,
    iterations: int = _ARGON2ID_DEFAULT_ITERATIONS,
    lanes: int = _ARGON2ID_DEFAULT_LANES,
    length: int = _ARGON2ID_DEFAULT_HASH_LEN,
    salt: bytes | None = None,
) -> str:
    """Hash a password with Argon2id and return a standard PHC-encoded string."""
    if not plain:
        raise ValueError("Password input must not be empty.")
    if not (_ARGON2ID_MIN_MEMORY_KIB <= memory_cost <= _ARGON2ID_MAX_MEMORY_KIB):
        raise ValueError("Argon2id memory_cost out of safe bounds.")
    if not (_ARGON2ID_MIN_ITERATIONS <= iterations <= _ARGON2ID_MAX_ITERATIONS):
        raise ValueError("Argon2id iterations out of safe bounds.")
    if not (_ARGON2ID_MIN_LANES <= lanes <= _ARGON2ID_MAX_LANES):
        raise ValueError("Argon2id lanes out of safe bounds.")
    if not (_ARGON2ID_MIN_HASH_BYTES <= length <= _ARGON2ID_MAX_HASH_BYTES):
        raise ValueError("Argon2id output length out of safe bounds.")

    resolved_salt = salt if salt is not None else os.urandom(_ARGON2ID_DEFAULT_SALT_LEN)
    if not (_ARGON2ID_MIN_SALT_BYTES <= len(resolved_salt) <= _ARGON2ID_MAX_SALT_BYTES):
        raise ValueError("Argon2id salt length out of safe bounds.")

    kdf = Argon2id(
        salt=resolved_salt,
        length=length,
        iterations=iterations,
        lanes=lanes,
        memory_cost=memory_cost,
    )
    derived = kdf.derive(plain.encode("utf-8"))
    return (
        f"$argon2id$v={_ARGON2ID_VERSION}"
        f"$m={memory_cost},t={iterations},p={lanes}"
        f"${_b64_nopad_encode(resolved_salt)}"
        f"${_b64_nopad_encode(derived)}"
    )


def verify_password(plain: str, encoded_hash: str) -> bool:
    """Verify a password against an Argon2id PHC hash in constant time (Fail-Closed)."""
    if not plain or not encoded_hash:
        return False
    parsed = _parse_argon2id_phc(encoded_hash)
    if parsed is None:
        return False
    memory_kib, iterations, lanes, salt, expected = parsed
    try:
        kdf = Argon2id(
            salt=salt,
            length=len(expected),
            iterations=iterations,
            lanes=lanes,
            memory_cost=memory_kib,
        )
        candidate = kdf.derive(plain.encode("utf-8"))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, expected)


def get_dummy_password_hash() -> str:
    """Return a lazily generated Argon2id hash used to equalize login timing on misses."""
    global _DUMMY_HASH_CACHE
    if _DUMMY_HASH_CACHE is None:
        _DUMMY_HASH_CACHE = hash_password(secrets.token_urlsafe(24))
    return _DUMMY_HASH_CACHE


class SessionTokenClaims(BaseModel):
    """Signed server-side claims stored inside ``swm_admin_session`` (no PII)."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    tenant_id: UUID
    membership_id: UUID
    user_auth_version: int
    membership_auth_version: int
    issued_at: int
    expires_at: int
    jti: str


def _sign_session_payload(payload_b64: str, signing_key: str) -> str:
    mac = hmac.new(
        signing_key.encode("utf-8"),
        _SESSION_DOMAIN_PREFIX + payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return _urlsafe_b64_encode(mac)


def create_session_token(claims: SessionTokenClaims, signing_key: str) -> str:
    """Serialize and HMAC-SHA256 sign ``SessionTokenClaims`` into a compact cookie value."""
    if not signing_key:
        raise ValueError("Signing key is required to create session value.")
    payload_bytes = json.dumps(
        claims.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    payload_b64 = _urlsafe_b64_encode(payload_bytes)
    signature = _sign_session_payload(payload_b64, signing_key)
    return f"{payload_b64}.{signature}"


def verify_session_token(
    raw_value: str | None,
    signing_key: str,
    *,
    now: int | None = None,
) -> SessionTokenClaims | None:
    """Verify signature, structure, and expiration of ``swm_admin_session`` (Fail-Closed)."""
    if not raw_value or not signing_key:
        return None
    parts = raw_value.split(".")
    if len(parts) != 2:
        return None
    payload_b64, provided_sig = parts
    if not payload_b64 or not provided_sig:
        return None
    expected_sig = _sign_session_payload(payload_b64, signing_key)
    if not hmac.compare_digest(provided_sig.encode("ascii"), expected_sig.encode("ascii")):
        return None
    try:
        decoded = _urlsafe_b64_decode(payload_b64)
        parsed_json = json.loads(decoded.decode("utf-8"))
        claims = SessionTokenClaims.model_validate(parsed_json)
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValidationError, ValueError):
        return None
    current_ts = int(datetime.now(UTC).timestamp()) if now is None else now
    if claims.expires_at <= current_ts or claims.issued_at > claims.expires_at:
        return None
    if claims.user_auth_version < 1 or claims.membership_auth_version < 1 or not claims.jti:
        return None
    return claims


def _sign_admin_csrf(
    session_jti: str,
    user_id: UUID,
    tenant_id: UUID,
    nonce: str,
    csrf_signing_key: str,
) -> str:
    payload = f"{_CSRF_DOMAIN_PREFIX}:{session_jti}:{user_id}:{tenant_id}:{nonce}".encode()
    digest = hmac.new(csrf_signing_key.encode("utf-8"), payload, hashlib.sha256).digest()
    return _urlsafe_b64_encode(digest)


def create_admin_csrf_token(
    *,
    session_jti: str,
    user_id: UUID,
    tenant_id: UUID,
    csrf_signing_key: str,
    nonce: str | None = None,
) -> str:
    """Create a >=128-bit nonce CSRF value HMAC-bound to the admin session identity."""
    if not session_jti or not csrf_signing_key:
        raise ValueError("session_jti and signing key are required for CSRF value generation.")
    resolved_nonce = nonce if nonce is not None else secrets.token_urlsafe(_ADMIN_CSRF_NONCE_BYTES)
    if not resolved_nonce or "." in resolved_nonce:
        raise ValueError("Invalid CSRF nonce.")
    signature = _sign_admin_csrf(session_jti, user_id, tenant_id, resolved_nonce, csrf_signing_key)
    return f"{resolved_nonce}.{signature}"


def verify_admin_csrf_double_submit(
    *,
    cookie_value: str | None,
    header_value: str | None,
    session_jti: str,
    user_id: UUID,
    tenant_id: UUID,
    csrf_signing_key: str,
) -> bool:
    """Verify constant-time double-submit equality and session-bound HMAC signature."""
    if not cookie_value or not header_value or not session_jti or not csrf_signing_key:
        return False
    if not hmac.compare_digest(cookie_value.encode("utf-8"), header_value.encode("utf-8")):
        return False
    parts = cookie_value.split(".")
    if len(parts) != 2:
        return False
    nonce, provided_sig = parts
    if not nonce or not provided_sig:
        return False
    expected_sig = _sign_admin_csrf(session_jti, user_id, tenant_id, nonce, csrf_signing_key)
    return hmac.compare_digest(provided_sig.encode("utf-8"), expected_sig.encode("utf-8"))


def _decode_base32_key(secret_b32: str) -> bytes:
    cleaned = re.sub(r"\s+", "", secret_b32).upper()
    if not cleaned:
        raise ValueError("TOTP key must not be empty.")
    padding = "=" * (-len(cleaned) % 8)
    return base64.b32decode(cleaned + padding, casefold=True)


def generate_totp_code(
    secret_b32: str,
    *,
    timestamp: int,
    step_seconds: int = 30,
    digits: int = 6,
) -> str:
    """Generate an RFC 6238 HMAC-SHA1 TOTP code."""
    if step_seconds <= 0 or not (6 <= digits <= 8):
        raise ValueError("Invalid TOTP parameters.")
    key = _decode_base32_key(secret_b32)
    counter = timestamp // step_seconds
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10**digits)).zfill(digits)


def verify_totp_code(
    secret_b32: str,
    code: str | None,
    *,
    now: datetime | None = None,
    step_seconds: int = 30,
    digits: int = 6,
    window: int = 1,
) -> bool:
    """Verify an RFC 6238 TOTP code in constant time within ``+-window`` time steps."""
    if not secret_b32 or not code:
        return False
    cleaned_code = code.strip()
    if not cleaned_code.isdigit() or len(cleaned_code) != digits:
        return False
    current_dt = datetime.now(UTC) if now is None else now
    current_ts = int(current_dt.timestamp())
    try:
        matched = False
        for delta in range(-window, window + 1):
            candidate = generate_totp_code(
                secret_b32,
                timestamp=current_ts + (delta * step_seconds),
                step_seconds=step_seconds,
                digits=digits,
            )
            if hmac.compare_digest(candidate.encode("ascii"), cleaned_code.encode("ascii")):
                matched = True
        return matched
    except (binascii.Error, ValueError):
        return False


__all__ = [
    "SessionTokenClaims",
    "create_admin_csrf_token",
    "create_session_token",
    "generate_totp_code",
    "get_dummy_password_hash",
    "hash_password",
    "is_valid_argon2id_phc",
    "verify_admin_csrf_double_submit",
    "verify_password",
    "verify_session_token",
    "verify_totp_code",
]
