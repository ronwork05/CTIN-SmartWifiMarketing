"""Shared test constants, clocks, in-memory repositories, and fixture builders."""

from __future__ import annotations

import base64
import re
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

from pydantic import SecretStr

from swm.adapters.hpe_instant_on import DEFAULT_ALLOWED_GRANT_HOSTS
from swm.config import AppEnv, Settings
from swm.core.crypto import hash_mac
from swm.db.enums import (
    ApStatus,
    CampaignRevisionStatus,
    CampaignStatus,
    LocationStatus,
    LocationType,
    TenantStatus,
)
from swm.db.seed import (
    SEED_ACTIVATED_AT,
    SEED_AP22_ID,
    SEED_AP_IDENTIFIER,
    SEED_AP_VENDOR_CODE,
    SEED_DEFAULT_CAMPAIGN_ID,
    SEED_DEFAULT_REVISION_ID,
    SEED_LOCATION_CODE,
    SEED_LOCATION_ID,
    SEED_POLICY_CONFIG,
    SEED_PORTAL_FLOW_CONFIG,
    SEED_SCHEDULE_CONFIG,
    SEED_SSID_MAP,
    SEED_TARGET_SCOPE,
    SEED_TENANT_CODE,
    SEED_TENANT_ID,
)
from swm.modules.cms import CampaignCandidateRecord
from swm.modules.nms import (
    AccessPointRecord,
    ApBindingBundle,
    LocationRecord,
    TenantRecord,
)

TEST_APP_SECRET = "test-app-secret-key-at-least-32-bytes-long"
TEST_CSRF_SECRET = "test-csrf-secret-key-at-least-32-bytes-long"
TEST_MAC_PEPPER = "test-mac-hash-pepper-at-least-32-bytes-long"
TEST_AAA_TOKEN = "test-internal-aaa-token-at-least-32-bytes-long"
SYNTHETIC_CLIENT_MAC = "02:11:22:33:44:55"
SYNTHETIC_AP_MAC = "02:AA:BB:CC:DD:EE"
SYNTHETIC_CLIENT_IP = "198.51.100.42"
SYNTHETIC_PROXY_IP = "203.0.113.10"

_HIDDEN_INPUT_RE = re.compile(r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"')


class MutableClock:
    """Deterministic controllable UTC clock for unit and integration tests."""

    def __init__(self, initial: datetime) -> None:
        self.now = initial

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: Any) -> datetime:
        self.now = self.now + timedelta(**kwargs)
        return self.now


def fixed_clock(ts: datetime) -> Callable[[], datetime]:
    """Return a zero-argument clock callable always yielding ``ts``."""
    return lambda: ts


class InMemoryApRepository:
    """In-memory ``ApRepository`` test double with optional location chain walk & error hook."""

    def __init__(
        self,
        bundles: Sequence[ApBindingBundle] = (),
        *,
        locations: Sequence[LocationRecord] = (),
        error: Exception | None = None,
    ) -> None:
        self._bundles = list(bundles)
        self._locations = {loc.location_id: loc for loc in locations}
        self._error = error

    def set_bundles(self, bundles: Sequence[ApBindingBundle]) -> None:
        self._bundles = list(bundles)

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


class InMemoryCampaignRepository:
    """In-memory ``CampaignRepository`` test double with optional tenant filtering & error hook."""

    def __init__(
        self,
        candidates: Sequence[CampaignCandidateRecord] = (),
        *,
        error: Exception | None = None,
        filter_by_tenant: bool = True,
    ) -> None:
        self._candidates = list(candidates)
        self._error = error
        self._filter_by_tenant = filter_by_tenant

    def set_candidates(self, candidates: Sequence[CampaignCandidateRecord]) -> None:
        self._candidates = list(candidates)

    async def list_active_candidates(
        self, tenant_id: uuid.UUID
    ) -> Sequence[CampaignCandidateRecord]:
        if self._error is not None:
            raise self._error
        if not self._filter_by_tenant:
            return list(self._candidates)
        return [c for c in self._candidates if c.tenant_id == tenant_id]


def make_dev_settings(
    *,
    env: AppEnv = AppEnv.DEV,
    database_url: str = "postgresql+asyncpg://swm:pass@localhost:5432/swm_test",
    allow_mock_adapter: bool = False,
    pii_key_byte: bytes = b"B",
) -> Settings:
    """Construct isolated dev/test ``Settings`` without relying on process env."""
    return Settings(
        env=env,
        database_url=SecretStr(database_url),
        app_secret_key=SecretStr(TEST_APP_SECRET),
        csrf_secret_key=SecretStr(TEST_CSRF_SECRET),
        mac_hash_pepper=SecretStr(TEST_MAC_PEPPER),
        pii_encryption_key=SecretStr(base64.urlsafe_b64encode(pii_key_byte * 32).decode("ascii")),
        allow_mock_adapter=allow_mock_adapter,
    )


def make_hpe_query(
    *,
    cmd: str = "login",
    mac: str = SYNTHETIC_CLIENT_MAC,
    network: str = "#CTIN-Lab-DemoBasic",
    ip: str = SYNTHETIC_CLIENT_IP,
    apmac: str = SYNTHETIC_AP_MAC,
    site: str = SEED_AP_IDENTIFIER,
    post: str = "captive-2022.aio.cloudauth.net",
    url: str = "http://captive.apple.com/hotspot-detect.html",
    **overrides: str,
) -> dict[str, str]:
    """Build a synthetic HPE Instant On AP22 redirect query payload."""
    params: dict[str, str] = {
        "cmd": cmd,
        "mac": mac,
        "network": network,
        "ip": ip,
        "apmac": apmac,
        "site": site,
        "post": post,
        "url": url,
    }
    params.update(overrides)
    return params


def make_ap_bundle(
    *,
    vendor_code: str = SEED_AP_VENDOR_CODE,
    ap_identifier: str = SEED_AP_IDENTIFIER,
    tenant_id: uuid.UUID = SEED_TENANT_ID,
    location_id: uuid.UUID = SEED_LOCATION_ID,
    ap_id: uuid.UUID = SEED_AP22_ID,
    allowed_hosts: Sequence[Any] = DEFAULT_ALLOWED_GRANT_HOSTS,
    tenant_status: TenantStatus = TenantStatus.ACTIVE,
    location_status: LocationStatus = LocationStatus.ACTIVE,
    ap_status: ApStatus = ApStatus.ACTIVE,
    ap_mac_hash: str | None = None,
    ssid_map: dict[str, Any] | None = None,
    location_timezone: str | None = "Asia/Ho_Chi_Minh",
    tenant_timezone: str = "Asia/Ho_Chi_Minh",
    ap_groups: tuple[str, ...] = ("lab-ap",),
) -> ApBindingBundle:
    """Build a synthetic ``ApBindingBundle`` seeded with CP1 constants."""
    effective_ap_mac_hash = ap_mac_hash
    if effective_ap_mac_hash is None:
        effective_ap_mac_hash = hash_mac(SYNTHETIC_AP_MAC, TEST_MAC_PEPPER, key_version="v1")
    return ApBindingBundle(
        tenant=TenantRecord(
            tenant_id=tenant_id,
            tenant_code=SEED_TENANT_CODE,
            status=tenant_status,
            timezone=tenant_timezone,
            locale="vi-VN",
            mac_hash_key_ref="env:SWM_MAC_HASH_PEPPER:v1",
        ),
        location=LocationRecord(
            location_id=location_id,
            tenant_id=tenant_id,
            parent_id=None,
            location_code=SEED_LOCATION_CODE,
            type=LocationType.SITE,
            timezone=location_timezone,
            status=location_status,
        ),
        access_point=AccessPointRecord(
            ap_id=ap_id,
            tenant_id=tenant_id,
            location_id=location_id,
            vendor_code=vendor_code,
            ap_identifier=ap_identifier,
            ap_mac_hash=effective_ap_mac_hash,
            ssid_map=SEED_SSID_MAP if ssid_map is None else ssid_map,
            capability_profile_json={},
            allowed_grant_hosts_json=list(allowed_hosts),
            adapter_version="0.1.0",
            status=ap_status,
            ap_groups=ap_groups,
        ),
    )


def make_default_campaign(tenant_id: uuid.UUID = SEED_TENANT_ID) -> CampaignCandidateRecord:
    """Build the synthetic published default campaign candidate."""
    return CampaignCandidateRecord(
        tenant_id=tenant_id,
        campaign_id=SEED_DEFAULT_CAMPAIGN_ID,
        campaign_name="Default Campaign",
        is_default=True,
        campaign_status=CampaignStatus.ACTIVE,
        revision_id=SEED_DEFAULT_REVISION_ID,
        revision_no=1,
        revision_status=CampaignRevisionStatus.PUBLISHED,
        priority=0,
        activated_at=SEED_ACTIVATED_AT,
        portal_flow_config=SEED_PORTAL_FLOW_CONFIG,
        policy_config=SEED_POLICY_CONFIG,
        schedule_config=SEED_SCHEDULE_CONFIG,
        target_scope_json=SEED_TARGET_SCOPE,
    )


def extract_hidden_inputs(html: str) -> dict[str, str]:
    """Extract name/value pairs of ``<input type="hidden">`` tags from SSR HTML."""
    return {match.group(1): match.group(2) for match in _HIDDEN_INPUT_RE.finditer(html)}
