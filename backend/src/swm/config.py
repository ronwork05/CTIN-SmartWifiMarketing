"""Application configuration with strict non-dev secret enforcement (SDD §6)."""

from __future__ import annotations

import base64
import binascii
import os
from collections.abc import Mapping
from enum import StrEnum
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

_DEV_DATABASE_URL = "postgresql+asyncpg://swm:dev-only-postgres-pass@localhost:5432/swm_dev"
_DEV_APP_SECRET_KEY = "dev-only-app-secret-key-not-for-production-32bytes"  # noqa: S105
_DEV_MAC_HASH_PEPPER = "dev-only-mac-hash-pepper-not-for-production-32bytes"
_DEV_PII_KEY_B64 = base64.urlsafe_b64encode(b"dev-only-aes256-pii-key-32-bytes").decode("ascii")

_DISALLOWED_SECRET_MARKERS = (
    "dev-only",
    "changeme",
    "placeholder",
    "replace-with",
    "replace_with",
    "replace-me",
    "replace_me",
    "example",
    "default",
)

_MIN_SECRET_LENGTH = 32
_AES256_KEY_BYTES = 32


class AppEnv(StrEnum):
    """Runtime environment classification."""

    DEV = "dev"
    CI = "ci"
    LAB = "lab"
    STAGING = "staging"
    PRODUCTION = "production"


def contains_disallowed_secret_marker(value: str) -> bool:
    """Return True if value contains unresolved placeholders or default/dev-only markers."""
    lowered = value.lower()
    if "<" in value or ">" in value:
        return True
    return any(marker in lowered for marker in _DISALLOWED_SECRET_MARKERS)


class Settings(BaseModel):
    """Immutable application settings validated at startup."""

    model_config = ConfigDict(frozen=True)

    env: AppEnv = AppEnv.PRODUCTION
    service_name: str = "swm-backend"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    database_url: SecretStr
    app_secret_key: SecretStr
    csrf_secret_key: SecretStr | None = None
    mac_hash_pepper: SecretStr
    mac_hash_key_version: str = Field(default="v1", min_length=1, max_length=32)
    pii_encryption_key: SecretStr
    pii_encryption_key_version: str = Field(default="v1", min_length=1, max_length=32)

    attempt_token_ttl_seconds: int = Field(default=300, ge=30, le=1800)
    grant_window_seconds: int = Field(default=120, ge=15, le=600)
    session_timeout_seconds: int = Field(default=900, ge=60, le=86400)
    allow_mock_adapter: bool = False

    @property
    def is_dev_like(self) -> bool:
        """Return True only in explicit dev or CI environments."""
        return self.env in {AppEnv.DEV, AppEnv.CI}

    @property
    def effective_csrf_secret_key(self) -> SecretStr:
        """Return dedicated CSRF signing key when configured, else fall back to app_secret_key."""
        return self.csrf_secret_key if self.csrf_secret_key is not None else self.app_secret_key

    @model_validator(mode="after")
    def _validate_security_posture(self) -> Settings:
        stripped_mac_ver = self.mac_hash_key_version.strip()
        if not stripped_mac_ver or ":" in stripped_mac_ver:
            raise ValueError("mac_hash_key_version must be non-empty and must not contain ':'.")
        stripped_pii_ver = self.pii_encryption_key_version.strip()
        if not stripped_pii_ver or ":" in stripped_pii_ver:
            raise ValueError(
                "pii_encryption_key_version must be non-empty and must not contain ':'."
            )
        raw_pii_key = self.pii_encryption_key.get_secret_value().strip()
        try:
            decoded_pii_key = base64.urlsafe_b64decode(raw_pii_key.encode("ascii"))
        except (binascii.Error, UnicodeEncodeError) as exc:
            raise ValueError("pii_encryption_key must be valid URL-safe base64.") from exc
        if len(decoded_pii_key) != _AES256_KEY_BYTES:
            raise ValueError("pii_encryption_key must decode to exactly 32 bytes for AES-256-GCM.")

        if self.is_dev_like:
            return self

        if self.allow_mock_adapter:
            raise ValueError("allow_mock_adapter cannot be enabled outside dev/ci environments.")

        db_url = self.database_url.get_secret_value().strip()
        if not db_url or contains_disallowed_secret_marker(db_url):
            raise ValueError("database_url must be explicitly configured without default markers.")

        for field_name, secret in (
            ("app_secret_key", self.app_secret_key),
            ("mac_hash_pepper", self.mac_hash_pepper),
            ("pii_encryption_key", self.pii_encryption_key),
        ):
            val = secret.get_secret_value().strip()
            if len(val) < _MIN_SECRET_LENGTH:
                raise ValueError(
                    f"{field_name} must be at least {_MIN_SECRET_LENGTH} characters in non-dev."
                )
            if contains_disallowed_secret_marker(val):
                raise ValueError(f"{field_name} contains a forbidden default/placeholder marker.")

        if self.csrf_secret_key is not None:
            csrf_val = self.csrf_secret_key.get_secret_value().strip()
            if len(csrf_val) < _MIN_SECRET_LENGTH:
                raise ValueError(
                    f"csrf_secret_key must be at least {_MIN_SECRET_LENGTH} characters in non-dev."
                )
            if contains_disallowed_secret_marker(csrf_val):
                raise ValueError("csrf_secret_key contains a forbidden default/placeholder marker.")

        return self

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        """Load settings from SWM_* environment variables with Fail-Closed non-dev behavior."""
        source = os.environ if environ is None else environ
        raw_env = source.get("SWM_ENV", AppEnv.PRODUCTION.value).strip().lower()
        env = AppEnv(raw_env)
        dev_like = env in {AppEnv.DEV, AppEnv.CI}

        def _require_or_dev_default(var_name: str, dev_default: str) -> SecretStr:
            raw = source.get(var_name)
            if raw is None or not raw.strip():
                if dev_like:
                    return SecretStr(dev_default)
                raise ValueError(
                    f"Missing required environment variable in non-dev mode: {var_name}"
                )
            return SecretStr(raw.strip())

        allow_mock_raw = source.get("SWM_ALLOW_MOCK_ADAPTER", "false").strip().lower()
        allow_mock = allow_mock_raw in {"1", "true", "yes"}

        raw_log_level = source.get("SWM_LOG_LEVEL", "INFO").strip().upper()
        log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        if raw_log_level in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            log_level = raw_log_level  # type: ignore[assignment]
        else:
            raise ValueError(f"Unsupported SWM_LOG_LEVEL: {raw_log_level}")

        raw_csrf_key = source.get("SWM_CSRF_SECRET_KEY")
        csrf_secret_key = (
            SecretStr(raw_csrf_key.strip())
            if raw_csrf_key is not None and raw_csrf_key.strip()
            else None
        )

        return cls(
            env=env,
            service_name=source.get("SWM_SERVICE_NAME", "swm-backend").strip() or "swm-backend",
            log_level=log_level,
            database_url=_require_or_dev_default("SWM_DATABASE_URL", _DEV_DATABASE_URL),
            app_secret_key=_require_or_dev_default("SWM_APP_SECRET_KEY", _DEV_APP_SECRET_KEY),
            csrf_secret_key=csrf_secret_key,
            mac_hash_pepper=_require_or_dev_default("SWM_MAC_HASH_PEPPER", _DEV_MAC_HASH_PEPPER),
            mac_hash_key_version=source.get("SWM_MAC_HASH_KEY_VERSION", "v1").strip() or "v1",
            pii_encryption_key=_require_or_dev_default("SWM_PII_ENCRYPTION_KEY", _DEV_PII_KEY_B64),
            pii_encryption_key_version=source.get("SWM_PII_KEY_VERSION", "v1").strip() or "v1",
            attempt_token_ttl_seconds=int(source.get("SWM_ATTEMPT_TOKEN_TTL_SECONDS", "300")),
            grant_window_seconds=int(source.get("SWM_GRANT_WINDOW_SECONDS", "120")),
            session_timeout_seconds=int(source.get("SWM_SESSION_TIMEOUT_SECONDS", "900")),
            allow_mock_adapter=allow_mock,
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached process settings."""
    return Settings.from_env()


def clear_settings_cache() -> None:
    """Reset cached settings (useful in isolated tests)."""
    get_settings.cache_clear()
