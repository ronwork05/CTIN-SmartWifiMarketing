"""Generic VendorAdapter contract tests (CP1-05; ADR-003, INV-2/3/4/5).

`AdapterContractSuite` is reusable: CP1-07 subclasses it with `hpe_instant_on`/`mock`
by overriding the `adapter_contract_case` fixture.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

import pytest

from swm.adapters import (
    TIER1_CAPABILITY_KEYS,
    TIER1_METHODS,
    TIER2_CAPABILITY_KEYS,
    TIER2_METHODS,
    AdapterCapabilityMatrix,
    AdapterIntegrationError,
    AdapterNotFoundError,
    AdapterNotSupportedError,
    AdapterRegistrationError,
    AdapterRegistry,
    AdapterUnreachableError,
    AdapterValidationError,
    BaseVendorAdapter,
    CapabilityState,
    EntryContext,
    GrantAction,
    GrantMethod,
    InvalidGrantTargetError,
    MockAdapterDisallowedError,
    ReconciliationKeys,
    ValidatedGrantTarget,
    VendorAdapter,
    invoke_tier2,
    validate_https_grant_url,
)
from swm.config import AppEnv, Settings
from swm.core.errors import ErrorCode


class ContractCaseProtocol(Protocol):
    """Structural view of conftest.AdapterContractCase."""

    @property
    def adapter(self) -> VendorAdapter: ...
    @property
    def valid_query(self) -> Mapping[str, str]: ...
    @property
    def valid_headers(self) -> Mapping[str, str]: ...
    @property
    def invalid_queries(self) -> list[Mapping[str, str]]: ...
    @property
    def allowed_hosts(self) -> list[str]: ...
    @property
    def disallowed_hosts(self) -> list[str]: ...
    @property
    def insecure_grant_query(self) -> Mapping[str, str]: ...
    @property
    def attempt_ref(self) -> str: ...
    @property
    def tier2_sample_args(self) -> dict[str, tuple[Any, ...]]: ...


RAW_MAC_RE = re.compile(r"(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}")


class AdapterContractSuite:
    """Contract every adapter implementation must satisfy."""

    def test_satisfies_protocol_with_12_methods(
        self, adapter_contract_case: ContractCaseProtocol
    ) -> None:
        adapter = adapter_contract_case.adapter
        assert isinstance(adapter, VendorAdapter)
        for name in (*TIER1_METHODS, *TIER2_METHODS):
            assert callable(getattr(adapter, name))
        assert len(TIER1_METHODS) == 6
        assert len(TIER2_METHODS) == 6

    def test_capability_matrix_is_complete_and_truthful(
        self, adapter_contract_case: ContractCaseProtocol
    ) -> None:
        matrix = adapter_contract_case.adapter.capabilities()
        assert isinstance(matrix, AdapterCapabilityMatrix)
        assert set(matrix.tier1) == set(TIER1_CAPABILITY_KEYS)
        assert set(matrix.tier2) == set(TIER2_CAPABILITY_KEYS)
        for op in TIER1_METHODS:
            assert matrix.state_of(op) == CapabilityState.SUPPORTED
        assert matrix.grant_methods

    def test_parse_entry_request_valid_and_no_raw_mac_in_repr(
        self, adapter_contract_case: ContractCaseProtocol
    ) -> None:
        case = adapter_contract_case
        ctx = case.adapter.parse_entry_request(case.valid_query, case.valid_headers)
        assert isinstance(ctx, EntryContext)
        assert ctx.vendor_code == case.adapter.capabilities().vendor_code
        assert RAW_MAC_RE.fullmatch(ctx.client_mac)
        assert ctx.client_mac == ctx.client_mac.upper()
        assert ctx.client_mac not in repr(ctx)
        assert ctx.client_mac not in str(ctx)
        for value in ctx.vendor_context.values():
            assert ctx.client_mac.lower() not in value.lower()
            assert not RAW_MAC_RE.search(value)

    def test_parse_entry_request_invalid_fails_closed(
        self, adapter_contract_case: ContractCaseProtocol
    ) -> None:
        case = adapter_contract_case
        assert case.invalid_queries
        for query in case.invalid_queries:
            with pytest.raises(AdapterValidationError) as exc_info:
                case.adapter.parse_entry_request(query, case.valid_headers)
            assert exc_info.value.http_status == 400
            assert exc_info.value.code == ErrorCode.VALIDATION

    def test_validate_grant_target_allowlist_and_https(
        self, adapter_contract_case: ContractCaseProtocol
    ) -> None:
        case = adapter_contract_case
        ctx = case.adapter.parse_entry_request(case.valid_query, case.valid_headers)
        target = case.adapter.validate_grant_target(ctx, case.allowed_hosts)
        assert isinstance(target, ValidatedGrantTarget)
        assert target.url.scheme == "https"
        assert target.host in case.allowed_hosts

        for hosts in (case.disallowed_hosts, []):
            with pytest.raises(InvalidGrantTargetError) as exc_info:
                case.adapter.validate_grant_target(ctx, hosts)
            assert exc_info.value.http_status == 403
            assert exc_info.value.code == ErrorCode.FORBIDDEN

        insecure_ctx = case.adapter.parse_entry_request(
            case.insecure_grant_query, case.valid_headers
        )
        with pytest.raises(InvalidGrantTargetError):
            case.adapter.validate_grant_target(insecure_ctx, case.allowed_hosts)

    def test_build_grant_action(self, adapter_contract_case: ContractCaseProtocol) -> None:
        case = adapter_contract_case
        ctx = case.adapter.parse_entry_request(case.valid_query, case.valid_headers)
        target = case.adapter.validate_grant_target(ctx, case.allowed_hosts)
        action = case.adapter.build_grant_action(ctx, target, case.attempt_ref)
        assert action.method in case.adapter.capabilities().grant_methods
        assert action.target == target
        for value in action.fields.values():
            if value:
                assert value not in repr(action)

    def test_build_decline_action(self, adapter_contract_case: ContractCaseProtocol) -> None:
        case = adapter_contract_case
        ctx = case.adapter.parse_entry_request(case.valid_query, case.valid_headers)
        decline = case.adapter.build_decline_action(ctx)
        assert decline.message_key.strip()
        assert isinstance(decline.retry_allowed, bool)

    def test_extract_reconciliation_keys_has_no_raw_mac(
        self, adapter_contract_case: ContractCaseProtocol
    ) -> None:
        case = adapter_contract_case
        ctx = case.adapter.parse_entry_request(case.valid_query, case.valid_headers)
        keys = case.adapter.extract_reconciliation_keys(ctx)
        assert isinstance(keys, ReconciliationKeys)
        dumped = keys.model_dump_json()
        assert not RAW_MAC_RE.search(dumped)
        assert ctx.client_mac not in dumped

    def test_tier2_capability_truth(self, adapter_contract_case: ContractCaseProtocol) -> None:
        case = adapter_contract_case
        adapter = case.adapter
        matrix = adapter.capabilities()
        for op in TIER2_METHODS:
            args = case.tier2_sample_args[op]
            state = matrix.state_of(op)
            if state == CapabilityState.SUPPORTED:
                result = getattr(adapter, op)(*args)
                assert isinstance(result, list if op == "discover" else dict)
                assert isinstance(
                    invoke_tier2(adapter, op, *args), list if op == "discover" else dict
                )
            else:
                with pytest.raises(AdapterNotSupportedError) as direct:
                    getattr(adapter, op)(*args)
                assert direct.value.code == ErrorCode.NOT_SUPPORTED
                assert direct.value.http_status in {501, 422}
                with pytest.raises(AdapterNotSupportedError) as gated:
                    invoke_tier2(adapter, op, *args)
                assert gated.value.operation == op
                assert gated.value.capability_state == state.value


class TestReferenceAdapterContract(AdapterContractSuite):
    """Runs the full contract against the test-only reference adapters."""


# ---------------------------------------------------------------------------
# Error taxonomy (04 §2.1)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (AdapterValidationError(), 400, ErrorCode.VALIDATION),
        (InvalidGrantTargetError(), 403, ErrorCode.FORBIDDEN),
        (AdapterNotSupportedError(), 501, ErrorCode.NOT_SUPPORTED),
        (AdapterIntegrationError(), 503, ErrorCode.ADAPTER_ERROR),
        (AdapterUnreachableError(), 503, ErrorCode.UNREACHABLE),
        (AdapterNotFoundError(), 404, ErrorCode.NOT_FOUND),
        (AdapterRegistrationError(), 503, ErrorCode.FAIL_CLOSED),
        (MockAdapterDisallowedError(), 503, ErrorCode.FAIL_CLOSED),
    ],
)
def test_error_taxonomy_status_and_code(error: Exception, status: int, code: ErrorCode) -> None:
    assert getattr(error, "http_status") == status  # noqa: B009
    assert getattr(error, "code") == code  # noqa: B009


def test_not_supported_error_metadata_and_envelope() -> None:
    err = AdapterNotSupportedError(
        vendor_code="x", operation="provision", capability_state="UNSUPPORTED"
    )
    assert "provision" in err.message
    assert err.to_dict("corr-1") == {
        "error": {"code": "NOT_SUPPORTED", "message": err.message, "correlation_id": "corr-1"}
    }
    assert AdapterNotSupportedError(http_status=422).http_status == 422


# ---------------------------------------------------------------------------
# DTO invariants
# ---------------------------------------------------------------------------


def _matrix_kwargs() -> dict[str, Any]:
    return {
        "vendor_code": "Demo",
        "adapter_version": "1",
        "tier1": dict.fromkeys(TIER1_CAPABILITY_KEYS, CapabilityState.SUPPORTED),
        "tier2": dict.fromkeys(TIER2_CAPABILITY_KEYS, CapabilityState.UNKNOWN),
        "grant_methods": [GrantMethod.HTML_FORM_POST],
    }


def test_matrix_rejects_missing_and_extra_keys() -> None:
    kwargs = _matrix_kwargs()
    assert AdapterCapabilityMatrix(**kwargs).vendor_code == "demo"
    missing = {**kwargs, "tier2": {k: v for k, v in kwargs["tier2"].items() if k != "discover"}}
    with pytest.raises(ValueError, match="missing"):
        AdapterCapabilityMatrix(**missing)
    extra = {**kwargs, "tier1": {**kwargs["tier1"], "bogus": CapabilityState.SUPPORTED}}
    with pytest.raises(ValueError, match="unexpected"):
        AdapterCapabilityMatrix(**extra)


def test_unknown_is_not_supported_and_effective_intersection() -> None:
    kwargs = _matrix_kwargs()
    matrix = AdapterCapabilityMatrix(**kwargs)
    assert matrix.is_supported("parse_entry_request") is True
    assert matrix.is_supported("discover") is False
    assert matrix.is_supported("nonexistent") is False

    eff = matrix.effective_with(
        binding_overrides={
            "parse_entry_request": CapabilityState.UNKNOWN,
            "validate_grant_target": CapabilityState.UNSUPPORTED,
            "build_grant_action": CapabilityState.SUPPORTED,
        },
        runtime_evidence={"build_grant_action": CapabilityState.SUPPORTED},
    )
    assert eff.state_of("parse_entry_request") == CapabilityState.UNKNOWN
    assert eff.state_of("validate_grant_target") == CapabilityState.UNSUPPORTED
    assert eff.state_of("build_grant_action") == CapabilityState.SUPPORTED


def test_validated_grant_target_invariants() -> None:
    ok = validate_https_grant_url("https://Portal.Vendor.Test/a", ["portal.vendor.test"])
    assert ok.host == "portal.vendor.test"
    with pytest.raises(ValueError):
        ValidatedGrantTarget(host="portal.vendor.test", url="http://portal.vendor.test/a")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ValidatedGrantTarget(host="other.test", url="https://portal.vendor.test/a")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ValidatedGrantTarget(host="portal.vendor.test", url="https://u:p@portal.vendor.test/a")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://portal.vendor.test/a",
        "https://evil.portal.vendor.test/a",
        "https://portal.vendor.test.evil.test/a",
        "https://portal.vendor.test@evil.test/a",
        "https://user:pw@portal.vendor.test/a",
        "ftp://portal.vendor.test/a",
        "https:///nohost",
    ],
)
def test_validate_https_grant_url_rejects_spoofing(url: str) -> None:
    with pytest.raises(InvalidGrantTargetError):
        validate_https_grant_url(url, ["portal.vendor.test"])


def test_reconciliation_keys_reject_raw_mac() -> None:
    with pytest.raises(ValueError):
        ReconciliationKeys(correlation_key="c", client_mac_hash="AA:BB:CC:11:22:33")
    with pytest.raises(ValueError):
        ReconciliationKeys(
            correlation_key="c", client_mac_hash="v1:ab", ap_mac_hash="aa-bb-cc-11-22-33"
        )
    with pytest.raises(ValueError):
        ReconciliationKeys(correlation_key="c", client_mac_hash="0200.0000.0001")
    with pytest.raises(ValueError):
        ReconciliationKeys(correlation_key="c", client_mac_hash="020000000001")
    with pytest.raises(ValueError):
        ReconciliationKeys(correlation_key="c", client_mac_hash="v1:020000000001")
    valid_sha256 = "v1:" + "a" * 64
    assert ReconciliationKeys(correlation_key="c", client_mac_hash=valid_sha256).ap_mac_hash is None


def test_grant_action_hides_fields_in_repr() -> None:
    target = validate_https_grant_url("https://portal.vendor.test/a", ["portal.vendor.test"])
    action = GrantAction(
        method=GrantMethod.HTML_FORM_POST,
        target=target,
        fields={"token": "one-time-secret-token-value"},
        radius_expected=True,
    )
    rendered = repr(action)
    assert "one-time-secret-token-value" not in rendered
    assert "fields" not in rendered


def test_invoke_tier2_rejects_unknown_operation(reference_tier1_adapter: BaseVendorAdapter) -> None:
    with pytest.raises(AdapterNotSupportedError) as exc_info:
        invoke_tier2(reference_tier1_adapter, "unknown_op")
    assert exc_info.value.operation == "unknown_op"
    assert exc_info.value.capability_state == CapabilityState.UNKNOWN.value


def test_entry_context_normalizes_and_hides_mac() -> None:
    ctx = EntryContext(
        vendor_code=" Demo ", ap_identifier=" ap ", client_mac="aabb.cc11.2233", ssid=None
    )
    assert ctx.vendor_code == "demo"
    assert ctx.client_mac == "AA:BB:CC:11:22:33"
    assert "AA:BB:CC" not in repr(ctx)


def test_base_adapter_tier2_defaults_raise(reference_tier1_adapter: BaseVendorAdapter) -> None:
    with pytest.raises(AdapterNotSupportedError):
        reference_tier1_adapter.provision("ap", {}, "k")


# ---------------------------------------------------------------------------
# AdapterRegistry & mock environment policy
# ---------------------------------------------------------------------------


def test_registry_register_get_has_unregister(
    reference_tier1_adapter: BaseVendorAdapter, reference_full_adapter: BaseVendorAdapter
) -> None:
    registry = AdapterRegistry(env=AppEnv.LAB)
    registry.register(reference_tier1_adapter)
    registry.register(reference_full_adapter)
    assert registry.get("REF_TIER1 ") is reference_tier1_adapter
    assert registry.has("ref_full") is True
    assert registry.has("nope") is False
    assert registry.list_vendor_codes() == ("ref_full", "ref_tier1")
    assert set(registry.list_capabilities()) == {"ref_full", "ref_tier1"}

    with pytest.raises(AdapterRegistrationError):
        registry.register(reference_tier1_adapter)
    registry.register(reference_tier1_adapter, replace=True)

    with pytest.raises(AdapterNotFoundError) as exc_info:
        registry.get("unknown")
    assert exc_info.value.http_status == 404
    registry.unregister("ref_full")
    with pytest.raises(AdapterNotFoundError):
        registry.unregister("ref_full")

    with pytest.raises(AdapterRegistrationError):
        registry.register(object())  # type: ignore[arg-type]


def test_registry_defaults_fail_closed_to_production_blocking_mock(
    stub_mock_adapter: BaseVendorAdapter,
) -> None:
    registry = AdapterRegistry()
    assert registry.env == AppEnv.PRODUCTION
    assert registry.allow_mock is False
    with pytest.raises(MockAdapterDisallowedError):
        registry.register(stub_mock_adapter)
    with pytest.raises(MockAdapterDisallowedError):
        registry.get("mock")
    assert registry.has("mock") is False


def test_registry_rejects_unknown_env() -> None:
    with pytest.raises(AdapterRegistrationError):
        AdapterRegistry(env="moon")


@pytest.mark.parametrize("env", ["lab", "staging", "production", AppEnv.LAB])
def test_registry_blocks_mock_outside_dev_ci(
    env: str | AppEnv, stub_mock_adapter: BaseVendorAdapter
) -> None:
    with pytest.raises(MockAdapterDisallowedError):
        AdapterRegistry(env=env, allow_mock=True)
    registry = AdapterRegistry(env=env)
    with pytest.raises(MockAdapterDisallowedError):
        registry.register(stub_mock_adapter)
    with pytest.raises(MockAdapterDisallowedError):
        registry.get("mock")
    assert registry.has("mock") is False
    registry.assert_environment_policy()


@pytest.mark.parametrize("env", ["dev", "ci"])
def test_registry_allows_mock_in_dev_ci_unless_disabled(
    env: str, stub_mock_adapter: BaseVendorAdapter
) -> None:
    registry = AdapterRegistry(env=env)
    registry.register(stub_mock_adapter)
    assert registry.get("mock") is stub_mock_adapter
    assert registry.has("mock") is True
    registry.assert_environment_policy()

    disabled = AdapterRegistry(env=env, allow_mock=False)
    with pytest.raises(MockAdapterDisallowedError):
        disabled.register(stub_mock_adapter)


def test_registry_assert_environment_policy_detects_violation(
    stub_mock_adapter: BaseVendorAdapter,
) -> None:
    registry = AdapterRegistry(env=AppEnv.DEV)
    registry.register(stub_mock_adapter)
    registry._env = AppEnv.PRODUCTION  # simulate runtime drift
    with pytest.raises(MockAdapterDisallowedError):
        registry.assert_environment_policy()


def test_registry_from_settings(stub_mock_adapter: BaseVendorAdapter) -> None:
    dev = AdapterRegistry.from_settings(
        Settings.from_env({"SWM_ENV": "dev", "SWM_ALLOW_MOCK_ADAPTER": "true"})
    )
    dev.register(stub_mock_adapter)
    ci_off = AdapterRegistry.from_settings(Settings.from_env({"SWM_ENV": "ci"}))
    assert ci_off.allow_mock is False
    with pytest.raises(MockAdapterDisallowedError):
        ci_off.register(stub_mock_adapter)


# ---------------------------------------------------------------------------
# INV-5 static guard for the adapter core
# ---------------------------------------------------------------------------


def test_no_vendor_branching_in_base_and_registry() -> None:
    adapters_dir = Path(__file__).resolve().parents[2] / "backend" / "src" / "swm" / "adapters"
    pattern = re.compile(r"\bif\b[^\n]*vendor[^\n]*==")
    for name in ("base.py", "registry.py"):
        text = (adapters_dir / name).read_text(encoding="utf-8")
        assert not pattern.search(text), f"vendor branching in {name}"
