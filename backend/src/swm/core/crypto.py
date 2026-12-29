"""Cryptographic primitives: MAC/identifier HMAC hashing & AES-256-GCM PII cipher."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import re
from collections.abc import Mapping

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_AES256_KEY_BYTES = 32
_GCM_NONCE_BYTES = 12
_HEX_12_RE = re.compile(r"^[0-9A-Fa-f]{12}$")
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_RAW_MAC_SUBSTRING_RE = re.compile(
    r"(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}"
    r"|(?:[0-9a-fA-F]{4}\.){2}[0-9a-fA-F]{4}"
    r"|(?<![0-9a-fA-F])[0-9a-fA-F]{12}(?![0-9a-fA-F])"
)


def contains_raw_mac(value: str) -> bool:
    """Return True if text contains a raw MAC (colon/hyphen, Cisco dot, or bare 12-hex).

    UUIDs are stripped first so UUID node segments never trigger false positives.
    """
    return bool(_RAW_MAC_SUBSTRING_RE.search(_UUID_RE.sub("", value)))


class CryptoError(Exception):
    """Raised when encryption, decryption, or key validation fails."""


def _to_key_bytes(key: str | bytes, *, min_len: int = 16) -> bytes:
    raw = key.encode() if isinstance(key, str) else key
    if len(raw) < min_len:
        raise ValueError(f"Key material must be at least {min_len} bytes.")
    return raw


def normalize_mac(mac: str) -> str:
    """Normalize MAC address (colon, hyphen, Cisco dot, or bare hex) to AA:BB:CC:DD:EE:FF."""
    stripped = mac.strip()
    if not stripped:
        raise ValueError("MAC address must not be empty.")
    compact = re.sub(r"[:\-.]", "", stripped)
    if not _HEX_12_RE.fullmatch(compact):
        raise ValueError("Invalid MAC address format.")
    upper = compact.upper()
    return ":".join(upper[i : i + 2] for i in range(0, 12, 2))


def hash_mac(
    mac: str,
    tenant_salt: str | bytes,
    *,
    key_version: str | None = None,
) -> str:
    """Compute salted HMAC-SHA256 hash of a normalized MAC address (A3 / INV-4)."""
    normalized_mac = normalize_mac(mac)
    salt_bytes = _to_key_bytes(tenant_salt)
    digest = hmac.new(salt_bytes, normalized_mac.encode("ascii"), hashlib.sha256).hexdigest()
    if key_version is not None:
        return f"{key_version}:{digest}"
    return digest


def hash_identifier(
    identifier: str,
    tenant_key: str | bytes,
    *,
    key_version: str | None = None,
) -> str:
    """Compute tenant-scoped HMAC-SHA256 hash for normalized lead identifiers (phone/email)."""
    normalized = re.sub(r"\s+", "", identifier.strip().lower())
    if not normalized:
        raise ValueError("Identifier must not be empty.")
    key_bytes = _to_key_bytes(tenant_key)
    digest = hmac.new(key_bytes, normalized.encode(), hashlib.sha256).hexdigest()
    if key_version is not None:
        return f"{key_version}:{digest}"
    return digest


def generate_aes256_key_b64() -> str:
    """Generate a URL-safe base64-encoded 32-byte key for AES-256-GCM."""
    return base64.urlsafe_b64encode(os.urandom(_AES256_KEY_BYTES)).decode("ascii")


def decode_aes256_key_b64(key_b64: str) -> bytes:
    """Decode a base64 AES-256 key and validate its 32-byte length."""
    try:
        key_bytes = base64.urlsafe_b64decode(key_b64.strip().encode("ascii"))
    except (binascii.Error, UnicodeEncodeError) as exc:
        raise CryptoError("Invalid base64 AES-256 key.") from exc
    if len(key_bytes) != _AES256_KEY_BYTES:
        raise CryptoError("AES-256 key must be exactly 32 bytes.")
    return key_bytes


class AesGcmCipher:
    """Versioned AES-256-GCM cipher supporting key rotation for at-rest PII (SDD §6)."""

    def __init__(self, keys: Mapping[str, bytes], active_version: str = "v1") -> None:
        if not keys:
            raise CryptoError("At least one encryption key must be provided.")
        if active_version not in keys:
            raise CryptoError(f"Active key version '{active_version}' is missing from keyring.")
        validated: dict[str, bytes] = {}
        for version, raw_key in keys.items():
            if not version or ":" in version:
                raise CryptoError(f"Invalid key version identifier: {version!r}")
            if len(raw_key) != _AES256_KEY_BYTES:
                raise CryptoError(f"Key '{version}' must be exactly {_AES256_KEY_BYTES} bytes.")
            validated[version] = raw_key
        self._keys = validated
        self._active_version = active_version

    @classmethod
    def from_base64_key(cls, key_b64: str, version: str = "v1") -> AesGcmCipher:
        """Instantiate single-key cipher from URL-safe base64 key string."""
        return cls(keys={version: decode_aes256_key_b64(key_b64)}, active_version=version)

    @property
    def active_version(self) -> str:
        """Return currently active key version used for encryption."""
        return self._active_version

    def encrypt(self, plaintext: str, *, associated_data: bytes | None = None) -> str:
        """Encrypt UTF-8 plaintext into '{version}:{b64_nonce}:{b64_ciphertext}'."""
        key = self._keys[self._active_version]
        nonce = os.urandom(_GCM_NONCE_BYTES)
        ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode(), associated_data)
        b64_nonce = base64.urlsafe_b64encode(nonce).decode("ascii")
        b64_ct = base64.urlsafe_b64encode(ciphertext).decode("ascii")
        return f"{self._active_version}:{b64_nonce}:{b64_ct}"

    def decrypt(self, token: str, *, associated_data: bytes | None = None) -> str:
        """Decrypt '{version}:{b64_nonce}:{b64_ciphertext}' using matching key version."""
        parts = token.split(":")
        if len(parts) != 3:
            raise CryptoError("Malformed encrypted payload.")
        version, b64_nonce, b64_ct = parts
        key = self._keys.get(version)
        if key is None:
            raise CryptoError(f"Unknown encryption key version: {version}")
        try:
            nonce = base64.urlsafe_b64decode(b64_nonce.encode("ascii"))
            ciphertext = base64.urlsafe_b64decode(b64_ct.encode("ascii"))
        except (binascii.Error, UnicodeEncodeError) as exc:
            raise CryptoError("Malformed base64 encoding in encrypted payload.") from exc
        if len(nonce) != _GCM_NONCE_BYTES:
            raise CryptoError("Invalid AES-GCM nonce length.")
        try:
            plaintext_bytes = AESGCM(key).decrypt(nonce, ciphertext, associated_data)
        except InvalidTag as exc:
            raise CryptoError("Decryption failed: authentication tag mismatch.") from exc
        return plaintext_bytes.decode("utf-8")
