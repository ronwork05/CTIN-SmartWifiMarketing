"""Contract and environment-guard tests for MockAdapter (`mock`, CP1-07)."""

from __future__ import annotations

import io
import logging
import re
from pathlib import Path
from typing import Any

import pytest
from conftest import AdapterContractCase
from test_adapter_contract import AdapterContractSuite

from swm.adapters import (
    TIER1_CAPABILITY_KEYS,
    TIER2_METHODS,
    AdapterNotSupportedError,
    AdapterRegistry,
    AdapterValidationError,
    CapabilityState,
    GrantMethod,
    MockAdapterDisallowedError,
    invoke_tier2,
)
from swm.adapters.mock import MockAdapter
from swm.config import AppEnv, Settings
from swm.core.errors import ErrorCode
from swm.core.logging import configure_logging

_SYNTHETIC_CLIENT_MAC = "02:00:00:00:00:22"
_SYNTHETIC_AP_MAC = "02:00:00:00:00:BB"
_SYNTHETIC_CLIENT_IP = "198.51.100.20"


def _valid_mock_query(**overrides: str) -> dict[str, str]:
    base = {
        "ap": "mock-ap-01",
        "mac": _SYNTHETIC_CLIENT_MAC,
        "ssid": "CTIN-Mock-SSID",
        "ip": _SYNTHETIC_CLIENT_IP,
        "apmac": _SYNTHETIC_AP_MAC,
        "grant": "https://mock-grant.swm.local/cgi-bin/login",
    }
    base.update(overrides)
    return base


@pytest.fixture
def mock_adapter() -> MockAdapter:
    return MockAdapter(env=AppEnv.DEV)


@pytest.fixture
def adapter_contract_case(mock_adapter: MockAdapter) -> AdapterContractCase:
    valid = _valid_mock_query()
    return AdapterContractCase(
        name="mock",
        adapter=mock_adapter,
        valid_query=valid,
        valid_headers={},
        invalid_queries=[
            {},
            {k: v for k, v in valid.items() if k != "ap"},
            {k: v for k, v in valid.items() if k != "mac"},
            {k: v for k, v in valid.items() if k != "grant"},
            {**valid, "mac": "bad-mac"},
            {**valid, "ip": "not-an-ip"},
        ],
        allowed_hosts=["mock-grant.swm.local"],
        disallowed_hosts=["other.swm.local"],
        insecure_grant_query=_valid_mock_query(grant="http://mock-grant.swm.local/cgi-bin/login"),
        attempt_ref="mock-attempt-0001",
    )


class TestMockAdapterContract(AdapterContractSuite):
    """Runs the shared VendorAdapter contract suite against MockAdapter."""


def test_mock_capabilities_tier1_supported_tier2_unsupported(mock_adapter: MockAdapter) -> None:
    matrix = mock_adapter.capabilities()
    assert matrix.vendor_code == "mock"
    for key in TIER1_CAPABILITY_KEYS:
        assert matrix.state_of(key) == CapabilityState.SUPPORTED
    for op in TIER2_METHODS:
        assert matrix.state_of(op) == CapabilityState.UNSUPPORTED
        assert matrix.is_supported(op) is False


@pytest.mark.parametrize(
    ("operation", "args"),
    [
        ("discover", ("profile-1",)),
        ("provision", ("ap-1", {"ssid": "Lab"}, "idem-1")),
        ("readback", ("ap-1",)),
        ("disconnect_session", ("sess-1", "idem-2")),
        ("apply_policy", ("sess-1", {"timeout": 900}, "idem-3")),
        ("fetch_telemetry", ("ap-1",)),
    ],
)
def test_mock_tier2_raises_not_supported(
    mock_adapter: MockAdapter, operation: str, args: tuple[Any, ...]
) -> None:
    with pytest.raises(AdapterNotSupportedError) as exc_info:
        invoke_tier2(mock_adapter, operation, *args)
    assert exc_info.value.code == ErrorCode.NOT_SUPPORTED
    assert exc_info.value.capability_state == CapabilityState.UNSUPPORTED.value


@pytest.mark.parametrize("env", [AppEnv.LAB, AppEnv.STAGING, AppEnv.PRODUCTION, "lab", "moon"])
def test_mock_adapter_disallowed_outside_dev_ci(env: AppEnv | str) -> None:
    with pytest.raises(MockAdapterDisallowedError):
        MockAdapter(env=env)


def test_mock_adapter_default_env_fails_closed() -> None:
    with pytest.raises(MockAdapterDisallowedError):
        MockAdapter()


@pytest.mark.parametrize("env", [AppEnv.DEV, AppEnv.CI, "dev", "ci"])
def test_mock_adapter_allowed_in_dev_ci(env: AppEnv | str) -> None:
    adapter = MockAdapter(env=env)
    assert adapter.env in {AppEnv.DEV, AppEnv.CI}


def test_mock_from_settings_requires_dev_ci_and_flag() -> None:
    dev_enabled = Settings.from_env({"SWM_ENV": "dev", "SWM_ALLOW_MOCK_ADAPTER": "true"})
    adapter = MockAdapter.from_settings(dev_enabled)
    assert adapter.env == AppEnv.DEV

    dev_disabled = Settings.from_env({"SWM_ENV": "dev", "SWM_ALLOW_MOCK_ADAPTER": "false"})
    with pytest.raises(MockAdapterDisallowedError):
        MockAdapter.from_settings(dev_disabled)

    registry_dev = AdapterRegistry.from_settings(dev_enabled)
    registry_dev.register(adapter)
    assert registry_dev.get("mock") is adapter


def test_mock_grant_methods_and_privacy_no_raw_mac_in_logs(mock_adapter: MockAdapter) -> None:
    stream = io.StringIO()
    configure_logging(level="DEBUG", stream=stream)

    with pytest.raises(AdapterValidationError) as exc_info:
        mock_adapter.parse_entry_request(_valid_mock_query(ip="bad-ip"), {})
    assert _SYNTHETIC_CLIENT_MAC not in exc_info.value.message

    ctx = mock_adapter.parse_entry_request(
        _valid_mock_query(acct_session_id="acct-mock-1"),
        {},
    )
    target = mock_adapter.validate_grant_target(ctx, ["mock-grant.swm.local"])
    action = mock_adapter.build_grant_action(ctx, target, "attempt-1")
    assert action.method == GrantMethod.HTML_FORM_POST
    assert action.radius_expected is False

    redirect_mock = MockAdapter(env=AppEnv.CI, default_grant_method=GrantMethod.HTTP_REDIRECT)
    redirect_action = redirect_mock.build_grant_action(ctx, target, "attempt-2")
    assert redirect_action.method == GrantMethod.HTTP_REDIRECT

    keys = mock_adapter.extract_reconciliation_keys(ctx)
    assert keys.acct_session_id == "acct-mock-1"
    assert keys.ap_mac_hash is not None
    assert _SYNTHETIC_CLIENT_MAC.lower() not in keys.model_dump_json().lower()
    assert _SYNTHETIC_AP_MAC.lower() not in keys.model_dump_json().lower()

    logged = stream.getvalue()
    assert _SYNTHETIC_CLIENT_MAC.lower() not in logged.lower()
    assert _SYNTHETIC_AP_MAC.lower() not in logged.lower()
    assert _SYNTHETIC_CLIENT_IP not in logged
    logging.getLogger("swm").handlers.clear()


def test_no_vendor_branching_in_mock_adapter() -> None:
    path = Path(__file__).resolve().parents[2] / "backend" / "src" / "swm" / "adapters" / "mock.py"
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"\bif\b[^\n]*vendor[^\n]*==", text)


def test_mock_accepts_uuid_ap_and_acct_session_id_and_decouples_mac_key_version() -> None:
    adapter = MockAdapter(env=AppEnv.DEV)
    ap_uuid = "550e8400-e29b-41d4-a716-446655440000"
    acct_uuid = "660e8400-e29b-41d4-a716-446655440001"
    ctx = adapter.parse_entry_request(_valid_mock_query(ap=ap_uuid, acct_session_id=acct_uuid), {})
    assert ctx.ap_identifier == ap_uuid
    assert adapter.extract_reconciliation_keys(ctx).acct_session_id == acct_uuid

    for raw_mac in ("AA:BB:CC:11:22:33", "aa-bb-cc-11-22-33", "aabb.cc11.2233", "aabbcc112233"):
        with pytest.raises(AdapterValidationError):
            adapter.parse_entry_request(_valid_mock_query(ap=raw_mac), {})

    settings = Settings.from_env(
        {
            "SWM_ENV": "dev",
            "SWM_ALLOW_MOCK_ADAPTER": "true",
            "SWM_PII_KEY_VERSION": "v9",
            "SWM_MAC_HASH_KEY_VERSION": "v3",
        }
    )
    from_settings = MockAdapter.from_settings(settings)
    keys = from_settings.extract_reconciliation_keys(
        from_settings.parse_entry_request(_valid_mock_query(), {})
    )
    assert keys.client_mac_hash.startswith("v3:")
