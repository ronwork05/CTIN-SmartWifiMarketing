"""Unit tests for CP1-02: config security, core UTC time, errors, crypto, and logging."""

from __future__ import annotations

import base64
import io
import json
import logging
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from swm.config import AppEnv, Settings, clear_settings_cache, get_settings
from swm.core.crypto import (
    AesGcmCipher,
    CryptoError,
    generate_aes256_key_b64,
    hash_identifier,
    hash_mac,
    normalize_mac,
)
from swm.core.errors import (
    ERROR_HTTP_STATUS,
    ErrorCode,
    FailClosedError,
    SwmError,
    TokenExpiredError,
    ValidationError,
)
from swm.core.logging import (
    bind_log_context,
    configure_logging,
    reset_log_context,
)
from swm.core.security import (
    MIN_TOKEN_BYTES,
    generate_attempt_token,
    generate_csrf_token,
    hash_token,
    mask_email,
    mask_mac,
    mask_phone,
    verify_csrf_token,
    verify_token_hash,
)
from swm.core.time import ensure_utc, is_within_drift, parse_iso_utc, to_iso_utc, utc_now


def _valid_non_dev_env(**overrides: str) -> dict[str, str]:
    valid_key = base64.urlsafe_b64encode(b"A" * 32).decode("ascii")
    env = {
        "SWM_ENV": "lab",
        "SWM_DATABASE_URL": "postgresql+asyncpg://swm_user:strong-non-dev-db-pass-987654321@db:5432/swm",
        "SWM_APP_SECRET_KEY": "prod-app-signing-key-with-high-entropy-value-0123456789",
        "SWM_MAC_HASH_PEPPER": "prod-mac-pepper-with-high-entropy-value-0123456789abcdef",
        "SWM_PII_ENCRYPTION_KEY": valid_key,
        "SWM_ALLOW_MOCK_ADAPTER": "false",
    }
    env.update(overrides)
    return env


# ---------------------------------------------------------------------------
# Config tests: Fail-Closed non-dev secret enforcement
# ---------------------------------------------------------------------------


def test_config_defaults_to_non_dev_and_fails_without_secrets() -> None:
    with pytest.raises(ValueError, match="Missing required environment variable"):
        Settings.from_env({})


@pytest.mark.parametrize("env_name", ["lab", "staging", "production"])
def test_config_rejects_missing_or_short_or_default_secrets_in_non_dev(env_name: str) -> None:
    missing_env = _valid_non_dev_env(SWM_ENV=env_name)
    del missing_env["SWM_APP_SECRET_KEY"]
    with pytest.raises(ValueError, match="SWM_APP_SECRET_KEY"):
        Settings.from_env(missing_env)

    short_env = _valid_non_dev_env(SWM_ENV=env_name, SWM_MAC_HASH_PEPPER="too-short")
    with pytest.raises(ValueError, match="at least 32"):
        Settings.from_env(short_env)

    marker_env = _valid_non_dev_env(
        SWM_ENV=env_name,
        SWM_APP_SECRET_KEY="dev-only-secret-that-should-be-blocked-everywhere-else",
    )
    with pytest.raises(ValueError, match="forbidden default/placeholder"):
        Settings.from_env(marker_env)

    placeholder_env = _valid_non_dev_env(
        SWM_ENV=env_name,
        SWM_DATABASE_URL="postgresql+asyncpg://user:<password>@db:5432/swm",
    )
    with pytest.raises(ValueError, match="database_url"):
        Settings.from_env(placeholder_env)


def test_config_blocks_mock_adapter_outside_dev_ci() -> None:
    env = _valid_non_dev_env(SWM_ENV="lab", SWM_ALLOW_MOCK_ADAPTER="true")
    with pytest.raises(ValueError, match="allow_mock_adapter"):
        Settings.from_env(env)


def test_config_allows_dev_and_ci_defaults_and_hides_secrets_in_repr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dev_settings = Settings.from_env({"SWM_ENV": "dev", "SWM_ALLOW_MOCK_ADAPTER": "true"})
    assert dev_settings.env == AppEnv.DEV
    assert dev_settings.is_dev_like is True
    assert dev_settings.allow_mock_adapter is True

    ci_settings = Settings.from_env({"SWM_ENV": "ci"})
    assert ci_settings.env == AppEnv.CI
    assert "dev-only-app-secret-key" not in repr(ci_settings)

    clear_settings_cache()
    monkeypatch.setenv("SWM_ENV", "dev")
    cached = get_settings()
    assert cached.env == AppEnv.DEV
    clear_settings_cache()


# ---------------------------------------------------------------------------
# UTC time helper tests
# ---------------------------------------------------------------------------


def test_utc_time_helpers_and_drift_check() -> None:
    now = utc_now()
    assert now.tzinfo == UTC

    naive = datetime(2026, 12, 17, 10, 0, 0)  # noqa: DTZ001
    with pytest.raises(ValueError, match="Naive datetime"):
        ensure_utc(naive)

    ict = timezone(timedelta(hours=7))
    local_dt = datetime(2026, 12, 17, 17, 30, 0, tzinfo=ict)
    assert to_iso_utc(local_dt) == "2026-12-17T10:30:00Z"

    parsed = parse_iso_utc("2026-12-17T17:30:00+07:00")
    assert parsed == datetime(2026, 12, 17, 10, 30, 0, tzinfo=UTC)
    assert parse_iso_utc("2026-12-17T10:30:00Z") == parsed

    assert is_within_drift(parsed, parsed + timedelta(seconds=5)) is True
    assert is_within_drift(parsed, parsed + timedelta(seconds=5.01)) is False


# ---------------------------------------------------------------------------
# Error taxonomy tests (SDD §5.4)
# ---------------------------------------------------------------------------


def test_error_codes_and_sdd_envelope_format() -> None:
    expected_codes = {
        "VALIDATION",
        "UNAUTHENTICATED",
        "FORBIDDEN",
        "NOT_FOUND",
        "CONFLICT",
        "NOT_SUPPORTED",
        "RATE_LIMIT",
        "UNREACHABLE",
        "TIMEOUT",
        "ADAPTER_ERROR",
        "TOKEN_EXPIRED",
        "FAIL_CLOSED",
    }
    assert {code.value for code in ErrorCode} == expected_codes
    assert set(ERROR_HTTP_STATUS.keys()) == set(ErrorCode)

    expired = TokenExpiredError()
    assert expired.http_status == 403
    assert expired.to_dict("corr-123") == {
        "error": {
            "code": "TOKEN_EXPIRED",
            "message": "Portal attempt token expired or already consumed.",
            "correlation_id": "corr-123",
        }
    }

    assert FailClosedError().http_status == 503
    assert ValidationError("bad input").http_status == 400
    assert isinstance(expired, SwmError)


# ---------------------------------------------------------------------------
# Security & Crypto tests
# ---------------------------------------------------------------------------


def test_attempt_token_entropy_and_sha256_hashing() -> None:
    with pytest.raises(ValueError, match="128 bits"):
        generate_attempt_token(MIN_TOKEN_BYTES - 1)

    raw = generate_attempt_token()
    assert len(raw) >= 32
    digest = hash_token(raw)
    assert len(digest) == 64
    assert raw not in digest
    assert verify_token_hash(raw, digest) is True
    assert verify_token_hash(f"{raw}x", digest) is False
    assert verify_token_hash("", digest) is False


def test_csrf_token_generation_and_fail_closed_verification() -> None:
    secret = "test-csrf-signing-secret-material"
    token = generate_csrf_token("attempt-001", secret)
    assert verify_csrf_token(token, "attempt-001", secret) is True
    assert verify_csrf_token(token, "attempt-002", secret) is False
    assert verify_csrf_token(token + "tamper", "attempt-001", secret) is False
    assert verify_csrf_token("invalid-format", "attempt-001", secret) is False
    assert verify_csrf_token("", "attempt-001", secret) is False


def test_mac_normalization_and_tenant_salted_hmac() -> None:
    expected = "AA:BB:CC:00:11:22"
    assert normalize_mac("aa-bb-cc-00-11-22") == expected
    assert normalize_mac("aabb.cc00.1122") == expected
    assert normalize_mac("aabbcc001122") == expected

    with pytest.raises(ValueError):
        normalize_mac("zz:bb:cc:00:11:22")

    h1 = hash_mac("aa:bb:cc:00:11:22", "tenant-salt-0001-secret", key_version="v1")
    h2 = hash_mac("AABB.CC00.1122", "tenant-salt-0001-secret", key_version="v1")
    h_other_tenant = hash_mac("aa:bb:cc:00:11:22", "tenant-salt-0002-secret", key_version="v1")

    assert h1 == h2
    assert h1.startswith("v1:")
    assert h1 != h_other_tenant
    assert "AA:BB:CC" not in h1.upper()

    id_hash_1 = hash_identifier(" 0900000123 ", "tenant-key-material-01")
    id_hash_2 = hash_identifier("0900000123", "tenant-key-material-01")
    assert id_hash_1 == id_hash_2


def test_aes_gcm_cipher_roundtrip_rotation_and_tamper_detection() -> None:
    key_v1_b64 = generate_aes256_key_b64()
    key_v2_b64 = generate_aes256_key_b64()
    key_v1 = base64.urlsafe_b64decode(key_v1_b64.encode("ascii"))
    key_v2 = base64.urlsafe_b64decode(key_v2_b64.encode("ascii"))

    cipher_v1 = AesGcmCipher.from_base64_key(key_v1_b64, version="v1")
    enc_v1 = cipher_v1.encrypt("Nguyen Van Test", associated_data=b"tenant:t1")
    assert enc_v1.startswith("v1:")
    assert "Nguyen" not in enc_v1

    cipher_v2 = AesGcmCipher(keys={"v1": key_v1, "v2": key_v2}, active_version="v2")
    assert cipher_v2.decrypt(enc_v1, associated_data=b"tenant:t1") == "Nguyen Van Test"

    enc_v2 = cipher_v2.encrypt("0900000999", associated_data=b"tenant:t1")
    assert enc_v2.startswith("v2:")
    assert cipher_v2.decrypt(enc_v2, associated_data=b"tenant:t1") == "0900000999"

    with pytest.raises(CryptoError):
        cipher_v2.decrypt(enc_v2, associated_data=b"tenant:wrong")

    tampered = enc_v2[:-1] + ("A" if enc_v2[-1] != "A" else "B")
    with pytest.raises(CryptoError):
        cipher_v2.decrypt(tampered, associated_data=b"tenant:t1")


def test_masking_helpers() -> None:
    assert mask_phone("0901234567") == "09***567"
    assert mask_email("khachhang@example.test") == "k***@example.test"
    assert mask_mac("aa-bb-cc-11-22-33") == "AA:BB:CC:XX:XX:XX"


# ---------------------------------------------------------------------------
# UTC JSON logging & Redaction tests (INV-4, NFR-08)
# ---------------------------------------------------------------------------


def test_utc_json_logging_context_and_redaction() -> None:
    stream = io.StringIO()
    logger = configure_logging(level="INFO", service_name="swm-test", stream=stream)
    try:
        tokens = bind_log_context(request_id="req-abc-123", correlation_id="corr-xyz-999")
        try:
            logger.info(
                "Entry from mac=AA:BB:CC:11:22:33 phone=0901234567 email=user@demo.test "
                "Authorization=Bearer super-secret-jwt-token password=my-secret-pass",
                extra={
                    "client_mac": "AA:BB:CC:11:22:33",
                    "client_mac_hash": "v1:deadbeef123456",
                    "token_hash": "abcdef9876543210",
                    "phone": "+84901234567",
                    "nested": {
                        "api_key": "secret-key-value",
                        "ap_mac_hash": "v1:cafebabe",
                    },
                },
            )
        finally:
            reset_log_context(tokens)

        raw_line = stream.getvalue().strip()
        record = json.loads(raw_line)

        assert record["timestamp"].endswith("Z")
        assert record["level"] == "INFO"
        assert record["service"] == "swm-test"
        assert record["request_id"] == "req-abc-123"
        assert record["correlation_id"] == "corr-xyz-999"

        # Sensitive values must never appear in plaintext anywhere in the emitted JSON line
        for forbidden in (
            "AA:BB:CC:11:22:33",
            "0901234567",
            "+84901234567",
            "user@demo.test",
            "super-secret-jwt-token",
            "my-secret-pass",
            "secret-key-value",
        ):
            assert forbidden not in raw_line

        # Safe hashed identifiers must remain intact for correlation & debugging
        assert record["extra"]["client_mac"] == "[REDACTED]"
        assert record["extra"]["phone"] == "[REDACTED]"
        assert record["extra"]["client_mac_hash"] == "v1:deadbeef123456"
        assert record["extra"]["token_hash"] == "abcdef9876543210"
        assert record["extra"]["nested"]["api_key"] == "[REDACTED]"
        assert record["extra"]["nested"]["ap_mac_hash"] == "v1:cafebabe"
    finally:
        logging.getLogger("swm").handlers.clear()


# ---------------------------------------------------------------------------
# INV-5 static guard: no vendor branching in backend/src/swm core/config
# ---------------------------------------------------------------------------


def test_zero_vendor_branching_in_swm_core() -> None:
    src_root = Path(__file__).resolve().parents[2] / "backend" / "src" / "swm"
    vendor_branch_re = re.compile(r"\bif\s+.*vendor\s*==")
    for py_file in src_root.rglob("*.py"):
        if "adapters" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8")
        assert not vendor_branch_re.search(content), f"Vendor branching found in {py_file}"
