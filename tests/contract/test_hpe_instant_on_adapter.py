"""Contract and unit tests for HpeInstantOnAdapter (`hpe_instant_on`, CP1-07)."""

from __future__ import annotations

import io
import logging
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from conftest import AdapterContractCase
from test_adapter_contract import AdapterContractSuite

from swm.adapters import (
    TIER1_CAPABILITY_KEYS,
    AdapterNotSupportedError,
    AdapterRegistry,
    AdapterValidationError,
    CapabilityState,
    GrantMethod,
    InvalidGrantTargetError,
    invoke_tier2,
)
from swm.adapters.hpe_instant_on import (
    DEFAULT_ALLOWED_GRANT_HOSTS,
    HPE_INSTANT_ON_VENDOR_CODE,
    REQUIRED_ENTRY_PARAMS,
    HpeInstantOnAdapter,
)
from swm.config import AppEnv, Settings
from swm.core.errors import ErrorCode
from swm.core.logging import configure_logging

_TEST_SALT = "hpe-instant-on-test-salt-material-32bytes"
_SYNTHETIC_CLIENT_MAC = "02:00:00:00:00:11"
_SYNTHETIC_AP_MAC = "02:00:00:00:00:AA"
_SYNTHETIC_CLIENT_IP = "198.51.100.10"


def _valid_ap22_query(**overrides: str) -> dict[str, str]:
    base = {
        "cmd": "login",
        "mac": _SYNTHETIC_CLIENT_MAC,
        "network": "#CTIN-Lab-DemoBasic",
        "ip": _SYNTHETIC_CLIENT_IP,
        "apmac": _SYNTHETIC_AP_MAC,
        "site": "ctin-lab-site-01",
        "post": "captive-2022.aio.cloudauth.net",
        "url": "https://example.com/landing",
    }
    base.update(overrides)
    return base


@pytest.fixture
def hpe_adapter() -> HpeInstantOnAdapter:
    return HpeInstantOnAdapter(mac_hash_salt=_TEST_SALT, mac_hash_key_version="v1")


@pytest.fixture
def adapter_contract_case(hpe_adapter: HpeInstantOnAdapter) -> AdapterContractCase:
    valid = _valid_ap22_query()
    invalid_queries: list[Mapping[str, str]] = [{}]
    for param in REQUIRED_ENTRY_PARAMS:
        invalid_queries.append({k: v for k, v in valid.items() if k != param})
        invalid_queries.append({**valid, param: "   "})
    invalid_queries.extend(
        [
            {**valid, "cmd": "logout"},
            {**valid, "mac": "not-a-mac"},
            {**valid, "apmac": "invalid-ap-mac"},
            {**valid, "ip": "999.999.999.999"},
            {**valid, "url": "javascript:alert(1)"},
        ]
    )
    return AdapterContractCase(
        name="hpe_instant_on",
        adapter=hpe_adapter,
        valid_query=valid,
        valid_headers={},
        invalid_queries=invalid_queries,
        allowed_hosts=list(DEFAULT_ALLOWED_GRANT_HOSTS),
        disallowed_hosts=["other.cloudauth.net"],
        insecure_grant_query=_valid_ap22_query(
            post="http://captive-2022.aio.cloudauth.net/cgi-bin/login"
        ),
        attempt_ref="attempt-0001:one-time-token-value",
    )


class TestHpeInstantOnAdapterContract(AdapterContractSuite):
    """Runs the shared VendorAdapter contract suite against HpeInstantOnAdapter."""


def test_capabilities_truth_for_ap22(hpe_adapter: HpeInstantOnAdapter) -> None:
    matrix = hpe_adapter.capabilities()
    assert matrix.vendor_code == HPE_INSTANT_ON_VENDOR_CODE
    for key in TIER1_CAPABILITY_KEYS:
        assert matrix.state_of(key) == CapabilityState.SUPPORTED

    for op in ("discover", "provision", "readback", "disconnect_session", "apply_policy"):
        assert matrix.state_of(op) == CapabilityState.UNSUPPORTED
        assert matrix.is_supported(op) is False

    assert matrix.state_of("fetch_telemetry") == CapabilityState.UNKNOWN
    assert matrix.is_supported("fetch_telemetry") is False
    assert GrantMethod.HTML_FORM_POST in matrix.grant_methods
    assert GrantMethod.RADIUS_AUTH in matrix.grant_methods


@pytest.mark.parametrize(
    ("operation", "args", "expected_state"),
    [
        ("discover", ("profile-1",), CapabilityState.UNSUPPORTED),
        ("provision", ("ap-1", {"ssid": "Lab"}, "idem-1"), CapabilityState.UNSUPPORTED),
        ("readback", ("ap-1",), CapabilityState.UNSUPPORTED),
        ("disconnect_session", ("sess-1", "idem-2"), CapabilityState.UNSUPPORTED),
        ("apply_policy", ("sess-1", {"timeout": 900}, "idem-3"), CapabilityState.UNSUPPORTED),
        ("fetch_telemetry", ("ap-1",), CapabilityState.UNKNOWN),
    ],
)
def test_tier2_operations_raise_not_supported_tc_cp1_10(
    hpe_adapter: HpeInstantOnAdapter,
    operation: str,
    args: tuple[Any, ...],
    expected_state: CapabilityState,
) -> None:
    with pytest.raises(AdapterNotSupportedError) as direct_exc:
        getattr(hpe_adapter, operation)(*args)
    assert direct_exc.value.code == ErrorCode.NOT_SUPPORTED
    assert direct_exc.value.http_status == 501
    assert direct_exc.value.vendor_code == HPE_INSTANT_ON_VENDOR_CODE
    assert direct_exc.value.operation == operation
    assert direct_exc.value.capability_state == expected_state.value

    with pytest.raises(AdapterNotSupportedError) as gated_exc:
        invoke_tier2(hpe_adapter, operation, *args)
    assert gated_exc.value.code == ErrorCode.NOT_SUPPORTED
    assert gated_exc.value.operation == operation
    assert gated_exc.value.capability_state == expected_state.value


@pytest.mark.parametrize("param", REQUIRED_ENTRY_PARAMS)
def test_parse_entry_requires_all_8_params(hpe_adapter: HpeInstantOnAdapter, param: str) -> None:
    missing = _valid_ap22_query()
    del missing[param]
    with pytest.raises(AdapterValidationError) as exc_info:
        hpe_adapter.parse_entry_request(missing, {})
    assert exc_info.value.http_status == 400

    blank = _valid_ap22_query(**{param: "   "})
    with pytest.raises(AdapterValidationError) as blank_exc:
        hpe_adapter.parse_entry_request(blank, {})
    assert blank_exc.value.http_status == 400


@pytest.mark.parametrize(
    "raw_mac",
    [
        "02:00:00:00:00:11",
        "02-00-00-00-00-11",
        "0200.0000.0011",
        "020000000011",
    ],
)
def test_parse_entry_normalizes_mac_formats_and_ipv6(
    hpe_adapter: HpeInstantOnAdapter, raw_mac: str
) -> None:
    ctx = hpe_adapter.parse_entry_request(
        _valid_ap22_query(mac=raw_mac, apmac="0200.0000.00aa", ip="2001:db8::10"),
        {},
    )
    assert ctx.client_mac == "02:00:00:00:00:11"
    assert ctx.client_ip == "2001:db8::10"
    assert ctx.ap_identifier == "ctin-lab-site-01"
    assert ctx.ssid == "#CTIN-Lab-DemoBasic"


@pytest.mark.parametrize(
    "bad_url",
    [
        "javascript:alert(1)",
        "ftp://example.com/file",
        "data:text/html,<script>1</script>",
        "https:///missing-host",
        "https://user:pass@example.com/landing",
        "not a url",
    ],
)
def test_parse_entry_rejects_malformed_or_unsafe_url(
    hpe_adapter: HpeInstantOnAdapter, bad_url: str
) -> None:
    with pytest.raises(AdapterValidationError):
        hpe_adapter.parse_entry_request(_valid_ap22_query(url=bad_url), {})


def test_parse_entry_ignores_spoofed_tenant_and_does_not_reflect_raw_url(
    hpe_adapter: HpeInstantOnAdapter,
) -> None:
    query = _valid_ap22_query(
        tenant_id="00000000-0000-4000-8000-999999999999",
        location_id="00000000-0000-4000-8000-888888888888",
        url="https://evil.example.net/phish?x=1",
    )
    ctx = hpe_adapter.parse_entry_request(query, {"X-Tenant-ID": "spoofed"})
    assert "tenant_id" not in ctx.vendor_context
    assert "location_id" not in ctx.vendor_context
    assert "url" not in ctx.vendor_context
    assert "apmac" not in ctx.vendor_context


def test_validate_grant_target_bare_host_and_full_https_url(
    hpe_adapter: HpeInstantOnAdapter,
) -> None:
    ctx_host = hpe_adapter.parse_entry_request(
        _valid_ap22_query(post="Captive-2022.AIO.CloudAuth.Net"), {}
    )
    target_host = hpe_adapter.validate_grant_target(ctx_host, list(DEFAULT_ALLOWED_GRANT_HOSTS))
    assert target_host.host == "captive-2022.aio.cloudauth.net"
    assert str(target_host.url) == "https://captive-2022.aio.cloudauth.net/cgi-bin/login"

    ctx_url = hpe_adapter.parse_entry_request(
        _valid_ap22_query(post="https://captive-2022.aio.cloudauth.net/cgi-bin/login"), {}
    )
    target_url = hpe_adapter.validate_grant_target(ctx_url, list(DEFAULT_ALLOWED_GRANT_HOSTS))
    assert target_url.host == "captive-2022.aio.cloudauth.net"


@pytest.mark.parametrize(
    "bad_post",
    [
        "http://captive-2022.aio.cloudauth.net/cgi-bin/login",
        "https://evil.captive-2022.aio.cloudauth.net/cgi-bin/login",
        "https://captive-2022.aio.cloudauth.net.evil.test/cgi-bin/login",
        "https://user:pw@captive-2022.aio.cloudauth.net/cgi-bin/login",
        "https://captive-2022.aio.cloudauth.net:8443/cgi-bin/login",
        "evil.cloudauth.net",
    ],
)
def test_validate_grant_target_rejects_spoofed_or_non_https_targets(
    hpe_adapter: HpeInstantOnAdapter, bad_post: str
) -> None:
    ctx = hpe_adapter.parse_entry_request(_valid_ap22_query(post=bad_post), {})
    with pytest.raises(InvalidGrantTargetError) as exc_info:
        hpe_adapter.validate_grant_target(ctx, list(DEFAULT_ALLOWED_GRANT_HOSTS))
    assert exc_info.value.http_status == 403
    assert exc_info.value.code == ErrorCode.FORBIDDEN


def test_build_grant_action_html_form_post_and_attempt_ref(
    hpe_adapter: HpeInstantOnAdapter,
) -> None:
    ctx = hpe_adapter.parse_entry_request(_valid_ap22_query(), {})
    target = hpe_adapter.validate_grant_target(ctx, list(DEFAULT_ALLOWED_GRANT_HOSTS))

    action = hpe_adapter.build_grant_action(ctx, target, "attempt-123:secret-once-token")
    assert action.method == GrantMethod.HTML_FORM_POST
    assert action.radius_expected is True
    assert action.fields["cmd"] == "authenticate"
    assert action.fields["user"] == "attempt-123"
    assert action.fields["password"] == "secret-once-token"
    assert "secret-once-token" not in repr(action)

    plain_action = hpe_adapter.build_grant_action(ctx, target, "attempt-only-ref")
    assert plain_action.fields["user"] == "attempt-only-ref"
    assert plain_action.fields["password"] == "attempt-only-ref"

    with pytest.raises(AdapterValidationError):
        hpe_adapter.build_grant_action(ctx, target, "   ")


def test_privacy_no_raw_mac_in_logs_errors_or_reconciliation_keys(
    hpe_adapter: HpeInstantOnAdapter,
) -> None:
    stream = io.StringIO()
    configure_logging(level="DEBUG", stream=stream)

    with pytest.raises(AdapterValidationError) as exc_info:
        hpe_adapter.parse_entry_request(
            _valid_ap22_query(mac=_SYNTHETIC_CLIENT_MAC, ip="bad-ip"), {}
        )
    assert _SYNTHETIC_CLIENT_MAC not in exc_info.value.message
    assert _SYNTHETIC_AP_MAC not in exc_info.value.message

    ctx = hpe_adapter.parse_entry_request(_valid_ap22_query(), {})
    keys = hpe_adapter.extract_reconciliation_keys(ctx)
    assert keys.ap_mac_hash is not None
    assert keys.ap_mac_hash.startswith("v1:")
    assert keys.client_mac_hash.startswith("v1:")
    assert _SYNTHETIC_CLIENT_MAC.lower() not in keys.model_dump_json().lower()
    assert _SYNTHETIC_AP_MAC.lower() not in keys.model_dump_json().lower()

    logged = stream.getvalue()
    assert _SYNTHETIC_CLIENT_MAC.lower() not in logged.lower()
    assert _SYNTHETIC_AP_MAC.lower() not in logged.lower()
    assert _SYNTHETIC_CLIENT_IP not in logged
    logging.getLogger("swm").handlers.clear()


def test_from_settings_and_registry_registration() -> None:
    settings = Settings.from_env({"SWM_ENV": "dev"})
    adapter = HpeInstantOnAdapter.from_settings(settings)
    registry = AdapterRegistry(env=AppEnv.LAB)
    registry.register(adapter)
    assert registry.get("hpe_instant_on") is adapter
    assert adapter.default_allowed_hosts == DEFAULT_ALLOWED_GRANT_HOSTS


def test_no_vendor_branching_in_hpe_adapter() -> None:
    path = (
        Path(__file__).resolve().parents[2]
        / "backend"
        / "src"
        / "swm"
        / "adapters"
        / "hpe_instant_on.py"
    )
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"\bif\b[^\n]*vendor[^\n]*==", text)


def test_parse_entry_accepts_uuid_site_and_still_rejects_raw_macs(
    hpe_adapter: HpeInstantOnAdapter,
) -> None:
    site_uuid = "550e8400-e29b-41d4-a716-446655440000"
    ctx = hpe_adapter.parse_entry_request(_valid_ap22_query(site=site_uuid), {})
    assert ctx.ap_identifier == site_uuid

    for raw_mac in ("AA:BB:CC:11:22:33", "aa-bb-cc-11-22-33", "aabb.cc11.2233", "aabbcc112233"):
        with pytest.raises(AdapterValidationError):
            hpe_adapter.parse_entry_request(_valid_ap22_query(site=raw_mac), {})
        with pytest.raises(AdapterValidationError):
            hpe_adapter.parse_entry_request(_valid_ap22_query(network=raw_mac), {})


def test_mac_hash_key_version_decoupled_from_pii_key_version() -> None:
    pii_rotated = Settings.from_env(
        {"SWM_ENV": "dev", "SWM_PII_KEY_VERSION": "v2", "SWM_MAC_HASH_KEY_VERSION": "v1"}
    )
    adapter_v1 = HpeInstantOnAdapter.from_settings(pii_rotated)
    ctx = adapter_v1.parse_entry_request(_valid_ap22_query(), {})
    keys_v1 = adapter_v1.extract_reconciliation_keys(ctx)
    assert keys_v1.client_mac_hash.startswith("v1:")
    assert keys_v1.ap_mac_hash is not None and keys_v1.ap_mac_hash.startswith("v1:")

    mac_rotated = Settings.from_env(
        {"SWM_ENV": "dev", "SWM_PII_KEY_VERSION": "v1", "SWM_MAC_HASH_KEY_VERSION": "v2"}
    )
    adapter_v2 = HpeInstantOnAdapter.from_settings(mac_rotated)
    keys_v2 = adapter_v2.extract_reconciliation_keys(
        adapter_v2.parse_entry_request(_valid_ap22_query(), {})
    )
    assert keys_v2.client_mac_hash.startswith("v2:")
    assert keys_v2.ap_mac_hash is not None and keys_v2.ap_mac_hash.startswith("v2:")
