"""Shared fixtures and reference adapters for the VendorAdapter contract suite (CP1-05).

The reference adapters here are test-only; they never replace `hpe_instant_on`/`mock`
(CP1-07), which must pass the same `AdapterContractSuite`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest

from swm.adapters import (
    TIER1_CAPABILITY_KEYS,
    TIER2_METHODS,
    AdapterCapabilityMatrix,
    AdapterValidationError,
    BaseVendorAdapter,
    CapabilityState,
    DeclineAction,
    EntryContext,
    GrantAction,
    GrantMethod,
    ReconciliationKeys,
    ValidatedGrantTarget,
    VendorAdapter,
    validate_https_grant_url,
)
from swm.core.crypto import hash_mac

_TEST_SALT = "reference-adapter-test-salt-material"

DEFAULT_TIER2_SAMPLE_ARGS: dict[str, tuple[Any, ...]] = {
    "discover": ("profile-ref-1",),
    "provision": ("ap-1", {"ssid": "Lab"}, "idem-1"),
    "readback": ("ap-1",),
    "disconnect_session": ("session-1", "idem-2"),
    "apply_policy": ("session-1", {"limit": 1}, "idem-3"),
    "fetch_telemetry": ("ap-1",),
}


@dataclass(frozen=True)
class AdapterContractCase:
    """Everything the generic contract suite needs to exercise an adapter."""

    name: str
    adapter: VendorAdapter
    valid_query: Mapping[str, str]
    valid_headers: Mapping[str, str]
    invalid_queries: list[Mapping[str, str]]
    allowed_hosts: list[str]
    disallowed_hosts: list[str]
    insecure_grant_query: Mapping[str, str]
    attempt_ref: str = "attempt-ref-0001"
    tier2_sample_args: dict[str, tuple[Any, ...]] = field(
        default_factory=lambda: dict(DEFAULT_TIER2_SAMPLE_ARGS)
    )


def build_matrix(
    vendor_code: str, tier2: Mapping[str, CapabilityState], notes: str = ""
) -> AdapterCapabilityMatrix:
    return AdapterCapabilityMatrix(
        vendor_code=vendor_code,
        adapter_version="0.0.1-test",
        tier1=dict.fromkeys(TIER1_CAPABILITY_KEYS, CapabilityState.SUPPORTED),
        tier2={op: tier2.get(op, CapabilityState.UNSUPPORTED) for op in TIER2_METHODS},
        grant_methods=[GrantMethod.HTML_FORM_POST],
        notes=notes,
    )


class _ReferenceBase(BaseVendorAdapter):
    _code = "ref"
    _tier2: Mapping[str, CapabilityState] = {}

    def capabilities(self) -> AdapterCapabilityMatrix:
        return build_matrix(self._code, self._tier2)

    def parse_entry_request(
        self, query: Mapping[str, str], headers: Mapping[str, str]
    ) -> EntryContext:
        ap = query.get("ap", "").strip()
        mac = query.get("mac", "").strip()
        if not ap or not mac:
            raise AdapterValidationError("Missing required entry parameters.")
        try:
            return EntryContext(
                vendor_code=self._code,
                ap_identifier=ap,
                ssid=query.get("ssid"),
                client_mac=mac,
                client_ip=query.get("ip"),
                vendor_context={k: v for k, v in query.items() if k in {"grant", "ssid", "ap"}},
            )
        except ValueError as exc:
            raise AdapterValidationError("Invalid entry parameters.") from exc

    def validate_grant_target(
        self, ctx: EntryContext, allowed_hosts: list[str]
    ) -> ValidatedGrantTarget:
        return validate_https_grant_url(ctx.vendor_context.get("grant", ""), allowed_hosts)

    def build_grant_action(
        self, ctx: EntryContext, target: ValidatedGrantTarget, attempt_ref: str
    ) -> GrantAction:
        return GrantAction(
            method=GrantMethod.HTML_FORM_POST,
            target=target,
            fields={"attempt_ref": attempt_ref},
            radius_expected=True,
        )

    def build_decline_action(self, ctx: EntryContext) -> DeclineAction:
        return DeclineAction(message_key="portal.declined", retry_allowed=True)

    def extract_reconciliation_keys(self, ctx: EntryContext) -> ReconciliationKeys:
        return ReconciliationKeys(
            correlation_key=f"{self._code}:{ctx.ap_identifier}",
            client_mac_hash=hash_mac(ctx.client_mac, _TEST_SALT, key_version="v1"),
            ap_mac_hash=None,
            acct_session_id=None,
        )


class ReferenceTier1Adapter(_ReferenceBase):
    """Mirrors AP22 shape: Tier 2 UNSUPPORTED, fetch_telemetry UNKNOWN."""

    _code = "ref_tier1"
    _tier2 = {"fetch_telemetry": CapabilityState.UNKNOWN}


class ReferenceFullAdapter(_ReferenceBase):
    """Declares discover/readback/disconnect_session as SUPPORTED."""

    _code = "ref_full"
    _tier2 = {
        "discover": CapabilityState.SUPPORTED,
        "readback": CapabilityState.SUPPORTED,
        "disconnect_session": CapabilityState.SUPPORTED,
        "fetch_telemetry": CapabilityState.UNKNOWN,
    }

    def discover(self, profile_ref: str) -> list[dict[str, Any]]:
        self.require_supported("discover")
        return [{"ap_id": "ap-1", "profile": profile_ref}]

    def readback(self, ap_id: str) -> dict[str, Any]:
        self.require_supported("readback")
        return {"ap_id": ap_id}

    def disconnect_session(self, session_ref: str, idempotency_key: str) -> dict[str, Any]:
        self.require_supported("disconnect_session")
        return {"session_ref": session_ref, "idempotency_key": idempotency_key}


class StubMockVendorAdapter(_ReferenceBase):
    """Test stub using vendor_code `mock` to exercise the registry environment guard."""

    _code = "mock"


def _make_case(name: str, adapter: VendorAdapter) -> AdapterContractCase:
    base = {
        "ap": "ap-site-1",
        "mac": "02:00:00:00:00:01",
        "ssid": "Lab-SSID",
        "ip": "198.51.100.5",
        "grant": "https://portal.vendor.test/cgi-bin/login",
    }
    return AdapterContractCase(
        name=name,
        adapter=adapter,
        valid_query=base,
        valid_headers={},
        invalid_queries=[
            {},
            {k: v for k, v in base.items() if k != "mac"},
            {k: v for k, v in base.items() if k != "ap"},
            {**base, "mac": "not-a-mac"},
        ],
        allowed_hosts=["portal.vendor.test"],
        disallowed_hosts=["other.vendor.test"],
        insecure_grant_query={**base, "grant": "http://portal.vendor.test/cgi-bin/login"},
    )


@pytest.fixture
def reference_tier1_adapter() -> ReferenceTier1Adapter:
    return ReferenceTier1Adapter()


@pytest.fixture
def reference_full_adapter() -> ReferenceFullAdapter:
    return ReferenceFullAdapter()


@pytest.fixture
def stub_mock_adapter() -> StubMockVendorAdapter:
    return StubMockVendorAdapter()


@pytest.fixture(params=["ref_tier1", "ref_full"])
def adapter_contract_case(request: pytest.FixtureRequest) -> AdapterContractCase:
    adapter: VendorAdapter = (
        ReferenceTier1Adapter() if request.param == "ref_tier1" else ReferenceFullAdapter()
    )
    return _make_case(str(request.param), adapter)
