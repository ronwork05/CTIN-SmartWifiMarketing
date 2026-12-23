"""CP1-16 integration tests: Capability Truth (TC-CP1-10), Zero Vendor Branching (TC-CP1-11),
and MockAdapter environment guard (Planning/04 §4).
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import SecretStr

from swm.adapters.base import CapabilityState
from swm.adapters.errors import AdapterNotSupportedError, MockAdapterDisallowedError
from swm.adapters.hpe_instant_on import HPE_INSTANT_ON_VENDOR_CODE
from swm.adapters.mock import MockAdapter
from swm.adapters.registry import AdapterRegistry, build_default_registry
from swm.config import AppEnv, Settings
from swm.core.errors import ErrorCode
from swm.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_SWM_DIR = REPO_ROOT / "backend" / "src" / "swm"
ZERO_VENDOR_SCRIPT = REPO_ROOT / "infra" / "scripts" / "check_zero_vendor_branching.py"

_DEV_APP_SECRET = "dev-test-app-secret-key-at-least-32-bytes"
_DEV_MAC_PEPPER = "dev-test-mac-hash-pepper-at-least-32-bytes"
_NON_DEV_DB_URL = "postgresql+asyncpg://swm:strong-non-dev-db-pass-9876543210@db:5432/swm"
_NON_DEV_APP_SECRET = "non-dev-app-secret-key-at-least-32-chars-01"
_NON_DEV_MAC_PEPPER = "non-dev-mac-hash-pepper-at-least-32-chars-02"
_NON_DEV_AAA_TOKEN = "non-dev-internal-aaa-token-at-least-32-chars-03"


def _make_settings(env: AppEnv, *, allow_mock: bool = False) -> Settings:
    key_b64 = base64.urlsafe_b64encode(b"E" * 32).decode("ascii")
    if env in {AppEnv.DEV, AppEnv.CI}:
        return Settings(
            env=env,
            database_url=SecretStr("postgresql+asyncpg://swm:pass@localhost:5432/swm_test"),
            app_secret_key=SecretStr(_DEV_APP_SECRET),
            mac_hash_pepper=SecretStr(_DEV_MAC_PEPPER),
            pii_encryption_key=SecretStr(key_b64),
            allow_mock_adapter=allow_mock,
        )
    return Settings(
        env=env,
        database_url=SecretStr(_NON_DEV_DB_URL),
        app_secret_key=SecretStr(_NON_DEV_APP_SECRET),
        mac_hash_pepper=SecretStr(_NON_DEV_MAC_PEPPER),
        pii_encryption_key=SecretStr(key_b64),
        allow_mock_adapter=allow_mock,
    )


def test_tc_cp1_10_ap22_capability_truth_and_tier2_not_supported() -> None:
    registry = build_default_registry(_make_settings(AppEnv.DEV, allow_mock=False))
    adapter = registry.get(HPE_INSTANT_ON_VENDOR_CODE)
    matrix = adapter.capabilities()

    assert matrix.vendor_code == HPE_INSTANT_ON_VENDOR_CODE
    assert all(state == CapabilityState.SUPPORTED for state in matrix.tier1.values())
    for op in ("discover", "provision", "readback", "disconnect_session", "apply_policy"):
        assert matrix.tier2[op] == CapabilityState.UNSUPPORTED
    assert matrix.tier2["fetch_telemetry"] == CapabilityState.UNKNOWN

    tier2_calls = [
        ("discover", lambda: adapter.discover("profile-lab")),
        ("provision", lambda: adapter.provision("ap-01", {"ssid": "lab"}, "idem-1")),
        ("readback", lambda: adapter.readback("ap-01")),
        ("disconnect_session", lambda: adapter.disconnect_session("sess-01", "idem-2")),
        ("apply_policy", lambda: adapter.apply_policy("sess-01", {"timeout": 900}, "idem-3")),
        ("fetch_telemetry", lambda: adapter.fetch_telemetry("ap-01")),
    ]
    for op_name, call in tier2_calls:
        with pytest.raises(AdapterNotSupportedError) as excinfo:
            call()
        err = excinfo.value
        assert err.code == ErrorCode.NOT_SUPPORTED
        assert err.http_status == 501
        assert err.operation == op_name

    # Verify FastAPI exception handler emits structured SDD §5.4 501 envelope
    app = create_app(_make_settings(AppEnv.DEV, allow_mock=False), manage_db_lifecycle=False)
    probe_router = APIRouter()

    @probe_router.get("/_probe/tier2-provision")
    async def _probe_provision() -> dict[str, str]:
        adapter.provision("ap-01", {"ssid": "lab"}, "idem-http")
        return {"status": "unreachable"}

    app.include_router(probe_router)
    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/_probe/tier2-provision")
    assert res.status_code == 501
    payload = res.json()
    assert payload["error"]["code"] == ErrorCode.NOT_SUPPORTED.value
    assert payload["error"]["correlation_id"]


def test_tc_cp1_11_zero_vendor_branching_static_check() -> None:
    assert ZERO_VENDOR_SCRIPT.is_file()
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(ZERO_VENDOR_SCRIPT), str(BACKEND_SWM_DIR), "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(proc.stdout)
    assert report["status"] == "PASS"
    assert report["finding_count"] == 0
    assert report["files_scanned"] > 0


@pytest.mark.parametrize("env_value", ["lab", "staging", "production"])
def test_mock_adapter_rejected_outside_dev_ci_environments(env_value: str) -> None:
    app_env = AppEnv(env_value)
    key_b64 = base64.urlsafe_b64encode(b"F" * 32).decode("ascii")

    # 1. Settings.from_env rejects SWM_ALLOW_MOCK_ADAPTER=true outside dev/ci
    with pytest.raises(ValueError, match="allow_mock_adapter"):
        Settings.from_env(
            {
                "SWM_ENV": env_value,
                "SWM_DATABASE_URL": _NON_DEV_DB_URL,
                "SWM_APP_SECRET_KEY": _NON_DEV_APP_SECRET,
                "SWM_MAC_HASH_PEPPER": _NON_DEV_MAC_PEPPER,
                "SWM_PII_ENCRYPTION_KEY": key_b64,
                "SWM_ALLOW_MOCK_ADAPTER": "true",
            }
        )

    # 2. AdapterRegistry blocks allow_mock=True, registration, and lookup of mock
    with pytest.raises(MockAdapterDisallowedError):
        AdapterRegistry(env=app_env, allow_mock=True)

    strict_registry = AdapterRegistry(env=app_env, allow_mock=False)
    dev_mock = MockAdapter(env=AppEnv.DEV)
    with pytest.raises(MockAdapterDisallowedError):
        strict_registry.register(dev_mock)
    with pytest.raises(MockAdapterDisallowedError):
        strict_registry.get("mock")

    # 3. Default registry & FastAPI app exclude mock outside dev/ci
    non_dev_settings = _make_settings(app_env, allow_mock=False)
    default_reg = build_default_registry(non_dev_settings)
    assert default_reg.has("mock") is False
    assert default_reg.has(HPE_INSTANT_ON_VENDOR_CODE) is True

    app = create_app(
        non_dev_settings,
        internal_aaa_token=_NON_DEV_AAA_TOKEN,
        manage_db_lifecycle=False,
    )
    assert app.state.runtime.adapter_registry.has("mock") is False
    assert app.state.runtime.adapter_registry.list_vendor_codes() == (HPE_INSTANT_ON_VENDOR_CODE,)


@pytest.mark.parametrize("app_env", [AppEnv.DEV, AppEnv.CI])
def test_mock_adapter_allowed_only_in_dev_and_ci(app_env: AppEnv) -> None:
    reg = build_default_registry(_make_settings(app_env, allow_mock=True))
    assert reg.has("mock") is True
    assert reg.has(HPE_INSTANT_ON_VENDOR_CODE) is True
    reg.assert_environment_policy()
