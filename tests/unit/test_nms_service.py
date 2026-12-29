"""Unit tests for CP1-08 NMS module (ApRegistry, anti-spoof, allowlist, INV-2, INV-5)."""

from __future__ import annotations

import inspect
import io
import logging
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError

from swm.adapters.base import EntryContext
from swm.core.errors import FailClosedError
from swm.core.logging import configure_logging
from swm.db.enums import ApStatus, LocationStatus, LocationType, TenantStatus
from swm.db.seed import (
    SEED_ALLOWED_GRANT_HOSTS,
    SEED_AP22_CAPABILITY_PROFILE,
    SEED_AP22_ID,
    SEED_AP_IDENTIFIER,
    SEED_AP_MAC_HASH,
    SEED_AP_VENDOR_CODE,
    SEED_LOCATION_CODE,
    SEED_LOCATION_ID,
    SEED_SSID_MAP,
    SEED_TENANT_CODE,
    SEED_TENANT_ID,
)
from swm.modules.nms import (
    AccessPointRecord,
    AmbiguousApBindingError,
    ApBindingBundle,
    ApBindingInactiveError,
    ApBindingNotFoundError,
    ApBindingSpoofError,
    ApRegistry,
    LocationRecord,
    SqlAlchemyApRepository,
    TenantRecord,
    UnsafeApConfigurationError,
    validate_allowed_grant_hosts,
)


class InMemoryApRepository:
    """In-memory ApRepository test double."""

    def __init__(
        self,
        *,
        bundles: Sequence[ApBindingBundle] = (),
        locations: Sequence[LocationRecord] = (),
        error: Exception | None = None,
    ) -> None:
        self._bundles = list(bundles)
        self._locations = {loc.location_id: loc for loc in locations}
        self._error = error

    async def find_by_vendor_and_identifier(
        self, vendor_code: str, ap_identifier: str
    ) -> Sequence[ApBindingBundle]:
        if self._error is not None:
            raise self._error
        return [
            b
            for b in self._bundles
            if b.access_point.vendor_code.lower() == vendor_code.lower()
            and b.access_point.ap_identifier == ap_identifier
        ]

    async def get_location_ancestors(
        self, tenant_id: uuid.UUID, location_id: uuid.UUID
    ) -> Sequence[LocationRecord]:
        if self._error is not None:
            raise self._error
        chain: list[LocationRecord] = []
        visited: set[uuid.UUID] = set()
        current_id: uuid.UUID | None = location_id
        while current_id is not None:
            if current_id in visited:
                break
            visited.add(current_id)
            loc = self._locations.get(current_id)
            if loc is None:
                break
            chain.append(loc)
            current_id = loc.parent_id
        return chain


def _make_seed_bundle(
    *,
    tenant_status: TenantStatus = TenantStatus.ACTIVE,
    location_status: LocationStatus = LocationStatus.ACTIVE,
    ap_status: ApStatus = ApStatus.ACTIVE,
    vendor_code: str = SEED_AP_VENDOR_CODE,
    ap_identifier: str = SEED_AP_IDENTIFIER,
    tenant_id: uuid.UUID = SEED_TENANT_ID,
    location_id: uuid.UUID = SEED_LOCATION_ID,
    ap_id: uuid.UUID = SEED_AP22_ID,
    ap_mac_hash: str | None = SEED_AP_MAC_HASH,
    allowed_hosts: Sequence[Any] = SEED_ALLOWED_GRANT_HOSTS,
    ssid_map: dict[str, Any] | None = None,
    location_timezone: str | None = None,
    tenant_timezone: str = "Asia/Ho_Chi_Minh",
    ap_groups: tuple[str, ...] = ("store-front",),
) -> ApBindingBundle:
    tenant = TenantRecord(
        tenant_id=tenant_id,
        tenant_code=SEED_TENANT_CODE,
        status=tenant_status,
        timezone=tenant_timezone,
        locale="vi-VN",
        mac_hash_key_ref="env:SWM_MAC_HASH_PEPPER:v1",
    )
    location = LocationRecord(
        location_id=location_id,
        tenant_id=tenant_id,
        parent_id=None,
        location_code=SEED_LOCATION_CODE,
        type=LocationType.SITE,
        timezone=location_timezone,
        status=location_status,
    )
    ap = AccessPointRecord(
        ap_id=ap_id,
        tenant_id=tenant_id,
        location_id=location_id,
        vendor_code=vendor_code,
        ap_identifier=ap_identifier,
        ap_mac_hash=ap_mac_hash,
        ssid_map=dict(SEED_SSID_MAP if ssid_map is None else ssid_map),
        capability_profile_json=dict(SEED_AP22_CAPABILITY_PROFILE),
        allowed_grant_hosts_json=list(allowed_hosts),
        adapter_version="0.1.0",
        status=ap_status,
        ap_groups=ap_groups,
    )
    return ApBindingBundle(tenant=tenant, location=location, access_point=ap)


@pytest.mark.asyncio
async def test_get_by_binding_resolves_server_authoritative_context() -> None:
    bundle = _make_seed_bundle()
    repo = InMemoryApRepository(bundles=[bundle], locations=[bundle.location])
    registry = ApRegistry(repo)

    ctx = await registry.get_by_binding(
        vendor_code="  HPE_INSTANT_ON  ",
        ap_identifier=f" {SEED_AP_IDENTIFIER} ",
        ssid="CTIN-Lab-DemoBasic",
        ap_mac_hash=SEED_AP_MAC_HASH,
    )

    assert ctx.tenant_id == SEED_TENANT_ID
    assert ctx.location_id == SEED_LOCATION_ID
    assert ctx.ap_id == SEED_AP22_ID
    assert ctx.vendor_code == "hpe_instant_on"
    assert ctx.allowed_grant_hosts == ("captive-2022.aio.cloudauth.net",)
    assert ctx.resolved_ssid == "CTIN-Lab-DemoBasic"
    assert ctx.location_path == (SEED_LOCATION_ID,)
    assert ctx.effective_timezone == "Asia/Ho_Chi_Minh"
    assert ctx.ap_groups == ("store-front",)


@pytest.mark.asyncio
async def test_get_by_binding_resolves_location_hierarchy_and_timezone_inheritance() -> None:
    tenant_id = uuid.UUID("00000000-0000-4000-8000-000000000111")
    site_id = uuid.UUID("00000000-0000-4000-8000-000000000211")
    bldg_id = uuid.UUID("00000000-0000-4000-8000-000000000212")
    floor_id = uuid.UUID("00000000-0000-4000-8000-000000000213")
    zone_id = uuid.UUID("00000000-0000-4000-8000-000000000214")

    site = LocationRecord(
        location_id=site_id,
        tenant_id=tenant_id,
        parent_id=None,
        location_code="site-1",
        type=LocationType.SITE,
        timezone="Asia/Bangkok",
    )
    bldg = LocationRecord(
        location_id=bldg_id,
        tenant_id=tenant_id,
        parent_id=site_id,
        location_code="bldg-a",
        type=LocationType.BUILDING,
        timezone=None,
    )
    floor = LocationRecord(
        location_id=floor_id,
        tenant_id=tenant_id,
        parent_id=bldg_id,
        location_code="floor-1",
        type=LocationType.FLOOR,
        timezone=None,
    )
    zone = LocationRecord(
        location_id=zone_id,
        tenant_id=tenant_id,
        parent_id=floor_id,
        location_code="zone-cafe",
        type=LocationType.ZONE,
        timezone=None,
    )
    bundle = ApBindingBundle(
        tenant=TenantRecord(
            tenant_id=tenant_id,
            tenant_code="t-multi",
            status=TenantStatus.ACTIVE,
            timezone="Etc/UTC",
            locale="vi-VN",
        ),
        location=zone,
        access_point=AccessPointRecord(
            ap_id=uuid.UUID("00000000-0000-4000-8000-000000000311"),
            tenant_id=tenant_id,
            location_id=zone_id,
            vendor_code="generic_radius_ap",
            ap_identifier="ap-zone-01",
            allowed_grant_hosts_json=["portal.example.test"],
        ),
    )
    repo = InMemoryApRepository(bundles=[bundle], locations=[site, bldg, floor, zone])
    ctx = await ApRegistry(repo).get_by_binding(
        vendor_code="generic_radius_ap",
        ap_identifier="ap-zone-01",
    )

    assert ctx.location_path == (site_id, bldg_id, floor_id, zone_id)
    assert ctx.effective_timezone == "Asia/Bangkok"
    assert ctx.vendor_code == "generic_radius_ap"


def test_get_by_binding_signature_does_not_accept_client_tenant_or_location() -> None:
    params = inspect.signature(ApRegistry.get_by_binding).parameters
    assert "tenant_id" not in params
    assert "location_id" not in params


@pytest.mark.asyncio
async def test_get_by_entry_context_ignores_spoofed_authority_and_never_logs_raw_mac() -> None:
    bundle = _make_seed_bundle()
    repo = InMemoryApRepository(bundles=[bundle], locations=[bundle.location])
    registry = ApRegistry(repo)

    stream = io.StringIO()
    configure_logging(level="INFO", service_name="swm-test", stream=stream)
    try:
        spoofed_tenant_id = "99999999-9999-4999-8999-999999999999"
        spoofed_location_id = "88888888-8888-4888-8888-888888888888"
        raw_client_mac = "AA:BB:CC:11:22:33"

        entry = EntryContext(
            vendor_code=SEED_AP_VENDOR_CODE,
            ap_identifier=SEED_AP_IDENTIFIER,
            ssid="CTIN-Lab-DemoAdvanced",
            client_mac=raw_client_mac,
            client_ip="192.0.2.10",
            vendor_context={
                "tenant_id": spoofed_tenant_id,
                "location_id": spoofed_location_id,
                "allowed_grant_hosts": "evil.example.com",
            },
        )

        ctx = await registry.get_by_entry_context(entry)
        assert ctx.tenant_id == SEED_TENANT_ID
        assert ctx.location_id == SEED_LOCATION_ID
        assert ctx.allowed_grant_hosts == ("captive-2022.aio.cloudauth.net",)

        log_output = stream.getvalue()
        assert "Ignored untrusted authority keys" in log_output
        assert raw_client_mac not in log_output
        assert spoofed_tenant_id not in log_output
        assert "evil.example.com" not in log_output
    finally:
        logging.getLogger("swm").handlers.clear()


@pytest.mark.asyncio
async def test_get_by_binding_rejects_unknown_malformed_and_ambiguous_bindings() -> None:
    b1 = _make_seed_bundle(tenant_id=uuid.UUID("00000000-0000-4000-8000-000000000101"))
    b2 = _make_seed_bundle(tenant_id=uuid.UUID("00000000-0000-4000-8000-000000000102"))

    empty_registry = ApRegistry(InMemoryApRepository())
    with pytest.raises(ApBindingNotFoundError):
        await empty_registry.get_by_binding(vendor_code="hpe_instant_on", ap_identifier="missing")
    with pytest.raises(ApBindingNotFoundError):
        await empty_registry.get_by_binding(vendor_code="bad vendor!", ap_identifier="ap-1")
    with pytest.raises(ApBindingNotFoundError):
        await empty_registry.get_by_binding(vendor_code="hpe_instant_on", ap_identifier="   ")

    ambiguous_registry = ApRegistry(
        InMemoryApRepository(bundles=[b1, b2], locations=[b1.location, b2.location])
    )
    with pytest.raises(AmbiguousApBindingError):
        await ambiguous_registry.get_by_binding(
            vendor_code=SEED_AP_VENDOR_CODE,
            ap_identifier=SEED_AP_IDENTIFIER,
        )


@pytest.mark.asyncio
async def test_get_by_binding_rejects_spoofed_mac_hash_and_ssid() -> None:
    bundle = _make_seed_bundle()
    repo = InMemoryApRepository(bundles=[bundle], locations=[bundle.location])
    registry = ApRegistry(repo)

    with pytest.raises(ApBindingSpoofError):
        await registry.get_by_binding(
            vendor_code=SEED_AP_VENDOR_CODE,
            ap_identifier=SEED_AP_IDENTIFIER,
            ap_mac_hash="v1:wrong-hash",
        )

    with pytest.raises(ApBindingSpoofError):
        await registry.get_by_binding(
            vendor_code=SEED_AP_VENDOR_CODE,
            ap_identifier=SEED_AP_IDENTIFIER,
            ssid="Rogue-SSID",
        )

    with pytest.raises(ApBindingSpoofError):
        await registry.get_by_binding(
            vendor_code=SEED_AP_VENDOR_CODE,
            ap_identifier=SEED_AP_IDENTIFIER,
            ssid="   ",
        )

    with pytest.raises(ApBindingSpoofError):
        await registry.get_by_binding(
            vendor_code=SEED_AP_VENDOR_CODE,
            ap_identifier=SEED_AP_IDENTIFIER,
            ssid=None,
            require_ssid=True,
        )

    bundle_no_hash = _make_seed_bundle(ap_mac_hash=None)
    repo_no_hash = InMemoryApRepository(
        bundles=[bundle_no_hash], locations=[bundle_no_hash.location]
    )
    with pytest.raises(ApBindingSpoofError):
        await ApRegistry(repo_no_hash).get_by_binding(
            vendor_code=SEED_AP_VENDOR_CODE,
            ap_identifier=SEED_AP_IDENTIFIER,
            ap_mac_hash=SEED_AP_MAC_HASH,
        )


@pytest.mark.asyncio
async def test_get_by_binding_rejects_inactive_entities_and_cross_tenant_ancestors() -> None:
    inactive_cases: tuple[dict[str, Any], ...] = (
        {"tenant_status": TenantStatus.SUSPENDED},
        {"location_status": LocationStatus.INACTIVE},
        {"ap_status": ApStatus.MAINTENANCE},
    )
    for kwargs in inactive_cases:
        b = _make_seed_bundle(**kwargs)
        reg = ApRegistry(InMemoryApRepository(bundles=[b], locations=[b.location]))
        with pytest.raises(ApBindingInactiveError):
            await reg.get_by_binding(
                vendor_code=SEED_AP_VENDOR_CODE,
                ap_identifier=SEED_AP_IDENTIFIER,
            )

    # Inactive ancestor location
    parent_id = uuid.UUID("00000000-0000-4000-8000-000000000290")
    child_id = uuid.UUID("00000000-0000-4000-8000-000000000291")
    parent_inactive = LocationRecord(
        location_id=parent_id,
        tenant_id=SEED_TENANT_ID,
        parent_id=None,
        location_code="parent",
        type=LocationType.SITE,
        status=LocationStatus.INACTIVE,
    )
    child_active = LocationRecord(
        location_id=child_id,
        tenant_id=SEED_TENANT_ID,
        parent_id=parent_id,
        location_code="child",
        type=LocationType.ZONE,
        status=LocationStatus.ACTIVE,
    )
    bundle_child = ApBindingBundle(
        tenant=_make_seed_bundle().tenant,
        location=child_active,
        access_point=AccessPointRecord(
            ap_id=SEED_AP22_ID,
            tenant_id=SEED_TENANT_ID,
            location_id=child_id,
            vendor_code=SEED_AP_VENDOR_CODE,
            ap_identifier=SEED_AP_IDENTIFIER,
            allowed_grant_hosts_json=SEED_ALLOWED_GRANT_HOSTS,
        ),
    )
    with pytest.raises(ApBindingInactiveError):
        await ApRegistry(
            InMemoryApRepository(bundles=[bundle_child], locations=[parent_inactive, child_active])
        ).get_by_binding(vendor_code=SEED_AP_VENDOR_CODE, ap_identifier=SEED_AP_IDENTIFIER)

    # Cross-tenant ancestor
    cross_parent = LocationRecord(
        location_id=parent_id,
        tenant_id=uuid.UUID("99999999-9999-4999-8999-999999999999"),
        parent_id=None,
        location_code="other-tenant-site",
        type=LocationType.SITE,
        status=LocationStatus.ACTIVE,
    )
    with pytest.raises(ApBindingSpoofError):
        await ApRegistry(
            InMemoryApRepository(bundles=[bundle_child], locations=[cross_parent, child_active])
        ).get_by_binding(vendor_code=SEED_AP_VENDOR_CODE, ap_identifier=SEED_AP_IDENTIFIER)


@pytest.mark.parametrize(
    "bad_hosts",
    [
        [],
        ["   "],
        ["http://captive.example.net"],
        ["https://captive.example.net"],
        ["*.cloudauth.net"],
        ["captive.example.net/cgi-bin/login"],
        ["captive.example.net:8443"],
        ["user@captive.example.net"],
        ["invalid host.net"],
        ["-bad.example.net"],
        ["localhost"],
        ["singlelabel"],
        ["127.0.0.1"],
        ["192.168.1.1"],
        [123],
    ],
)
def test_validate_allowed_grant_hosts_rejects_unsafe_values(bad_hosts: list[Any]) -> None:
    with pytest.raises(UnsafeApConfigurationError):
        validate_allowed_grant_hosts(bad_hosts)


@pytest.mark.asyncio
async def test_get_by_binding_skips_ancestor_query_for_root_location() -> None:
    bundle = _make_seed_bundle()
    repo = InMemoryApRepository(bundles=[bundle], locations=[bundle.location])
    spy = AsyncMock(wraps=repo.get_location_ancestors)
    repo.get_location_ancestors = spy  # type: ignore[method-assign]

    ctx = await ApRegistry(repo).get_by_binding(
        vendor_code=SEED_AP_VENDOR_CODE,
        ap_identifier=SEED_AP_IDENTIFIER,
    )
    assert ctx.location_path == (SEED_LOCATION_ID,)
    spy.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_by_binding_fails_closed_on_cyclic_tree_and_db_error() -> None:
    loc_a_id = uuid.UUID("00000000-0000-4000-8000-000000000251")
    loc_b_id = uuid.UUID("00000000-0000-4000-8000-000000000252")
    loc_a = LocationRecord(
        location_id=loc_a_id,
        tenant_id=SEED_TENANT_ID,
        parent_id=loc_b_id,
        location_code="a",
        type=LocationType.ZONE,
    )
    loc_b = LocationRecord(
        location_id=loc_b_id,
        tenant_id=SEED_TENANT_ID,
        parent_id=loc_a_id,
        location_code="b",
        type=LocationType.FLOOR,
    )
    cyclic_bundle = ApBindingBundle(
        tenant=_make_seed_bundle().tenant,
        location=loc_a,
        access_point=AccessPointRecord(
            ap_id=SEED_AP22_ID,
            tenant_id=SEED_TENANT_ID,
            location_id=loc_a_id,
            vendor_code=SEED_AP_VENDOR_CODE,
            ap_identifier=SEED_AP_IDENTIFIER,
            allowed_grant_hosts_json=SEED_ALLOWED_GRANT_HOSTS,
        ),
    )
    with pytest.raises(UnsafeApConfigurationError):
        await ApRegistry(
            InMemoryApRepository(bundles=[cyclic_bundle], locations=[loc_a, loc_b])
        ).get_by_binding(vendor_code=SEED_AP_VENDOR_CODE, ap_identifier=SEED_AP_IDENTIFIER)

    with pytest.raises(FailClosedError):
        await ApRegistry(InMemoryApRepository(error=RuntimeError("db down"))).get_by_binding(
            vendor_code=SEED_AP_VENDOR_CODE, ap_identifier=SEED_AP_IDENTIFIER
        )


@pytest.mark.asyncio
async def test_sqlalchemy_ap_repository_query_and_fail_closed() -> None:
    stmt = SqlAlchemyApRepository.build_binding_query("hpe_instant_on", "ap-1")
    compiled = str(stmt.compile())
    assert "access_points" in compiled
    assert "locations" in compiled
    assert "tenants" in compiled
    assert "ap_identifier" in compiled
    assert "lower(" not in compiled.lower()

    cte_stmt = SqlAlchemyApRepository.build_location_ancestors_query(
        SEED_TENANT_ID, SEED_LOCATION_ID
    )
    compiled_cte = str(
        cte_stmt.compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
    )
    assert "WITH RECURSIVE" in compiled_cte

    mock_session = AsyncMock()
    mock_session.execute.side_effect = OperationalError("SELECT 1", {}, Exception("conn lost"))
    repo = SqlAlchemyApRepository(mock_session)
    with pytest.raises(FailClosedError):
        await repo.find_by_vendor_and_identifier("hpe_instant_on", "ap-1")

    mock_session.scalars.side_effect = OperationalError("SELECT 1", {}, Exception("conn lost"))
    with pytest.raises(FailClosedError):
        await repo.get_location_ancestors(SEED_TENANT_ID, SEED_LOCATION_ID)


def test_nms_contains_no_vendor_branching() -> None:
    nms_dir = Path(__file__).resolve().parents[2] / "backend" / "src" / "swm" / "modules" / "nms"
    for py_file in nms_dir.glob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        assert "hpe_instant_on" not in content
        assert "if vendor" not in content
