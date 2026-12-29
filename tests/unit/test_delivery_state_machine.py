"""Unit tests for CP1-10: delivery PortalService, atomic state machine, anti-replay, INV-1/2/4/5."""

from __future__ import annotations

import ast
import asyncio
import io
import json
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError

from swm.adapters.base import (
    TIER1_CAPABILITY_KEYS,
    TIER2_CAPABILITY_KEYS,
    AdapterCapabilityMatrix,
    BaseVendorAdapter,
    CapabilityState,
    DeclineAction,
    EntryContext,
    GrantAction,
    GrantMethod,
    ReconciliationKeys,
    ValidatedGrantTarget,
)
from swm.adapters.errors import (
    AdapterIntegrationError,
    AdapterNotSupportedError,
    AdapterValidationError,
    InvalidGrantTargetError,
)
from swm.adapters.hpe_instant_on import (
    DEFAULT_ALLOWED_GRANT_HOSTS,
    HPE_INSTANT_ON_VENDOR_CODE,
    HpeInstantOnAdapter,
)
from swm.adapters.mock import MockAdapter
from swm.adapters.registry import MOCK_VENDOR_CODE, AdapterRegistry
from swm.config import AppEnv
from swm.core.crypto import hash_mac
from swm.core.errors import ErrorCode, FailClosedError
from swm.core.logging import configure_logging
from swm.core.security import hash_token
from swm.db.enums import (
    PORTAL_ATTEMPT_ALLOWED_TRANSITIONS,
    AnalyticsEventType,
    ApStatus,
    CampaignRevisionStatus,
    CampaignStatus,
    LocationStatus,
    LocationType,
    PortalAttemptStatus,
    SessionLifecycleState,
    SessionObservationState,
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
from swm.modules.analytics import EventIngest, InMemoryAnalyticsEventRepository
from swm.modules.cms import (
    CampaignCandidateRecord,
    CampaignResolver,
    DefaultCampaignMissingError,
)
from swm.modules.delivery import (
    AtomicAttemptUpdateResult,
    AttemptExpiredError,
    AttemptNotFoundError,
    AttemptReplayError,
    CsrfValidationError,
    InMemoryDeliveryRepository,
    InvalidStateTransitionError,
    NetworkSessionRecord,
    PortalDecisionChoice,
    PortalDecisionInput,
    PortalService,
    SqlAlchemyDeliveryRepository,
    assert_transition,
    can_transition,
    is_terminal,
)
from swm.modules.nms import (
    AccessPointRecord,
    ApBindingBundle,
    ApBindingInactiveError,
    ApBindingNotFoundError,
    ApBindingSpoofError,
    ApRegistry,
    LocationRecord,
    TenantRecord,
)

_TEST_APP_SECRET = "test-app-secret-key-at-least-32-bytes-long"
_TEST_MAC_PEPPER = "test-mac-hash-pepper-at-least-32-bytes-long"
_SYNTHETIC_CLIENT_MAC = "02:11:22:33:44:55"
_SYNTHETIC_AP_MAC = "02:AA:BB:CC:DD:EE"
_SYNTHETIC_CLIENT_IP = "198.51.100.42"


class _MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.now = initial

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: Any) -> datetime:
        self.now = self.now + timedelta(**kwargs)
        return self.now


class _InMemoryApRepo:
    def __init__(
        self,
        *,
        bundles: Sequence[ApBindingBundle] = (),
        locations: Sequence[LocationRecord] = (),
    ) -> None:
        self._bundles = list(bundles)
        self._locations = {loc.location_id: loc for loc in locations}

    def set_bundles(self, bundles: Sequence[ApBindingBundle]) -> None:
        self._bundles = list(bundles)

    async def find_by_vendor_and_identifier(
        self, vendor_code: str, ap_identifier: str
    ) -> Sequence[ApBindingBundle]:
        return [
            b
            for b in self._bundles
            if b.access_point.vendor_code.lower() == vendor_code.lower()
            and b.access_point.ap_identifier == ap_identifier
        ]

    async def get_location_ancestors(
        self, tenant_id: uuid.UUID, location_id: uuid.UUID
    ) -> Sequence[LocationRecord]:
        return [loc for loc in self._locations.values() if loc.tenant_id == tenant_id]


class _InMemoryCampaignRepo:
    def __init__(self, candidates: Sequence[CampaignCandidateRecord] = ()) -> None:
        self._candidates = list(candidates)

    def set_candidates(self, candidates: Sequence[CampaignCandidateRecord]) -> None:
        self._candidates = list(candidates)

    async def list_active_candidates(
        self, tenant_id: uuid.UUID
    ) -> Sequence[CampaignCandidateRecord]:
        return [c for c in self._candidates if c.tenant_id == tenant_id]


def _make_ap_bundle(
    *,
    vendor_code: str = SEED_AP_VENDOR_CODE,
    ap_identifier: str = SEED_AP_IDENTIFIER,
    tenant_id: uuid.UUID = SEED_TENANT_ID,
    location_id: uuid.UUID = SEED_LOCATION_ID,
    ap_id: uuid.UUID = SEED_AP22_ID,
    allowed_hosts: Sequence[str] = DEFAULT_ALLOWED_GRANT_HOSTS,
    tenant_status: TenantStatus = TenantStatus.ACTIVE,
    location_status: LocationStatus = LocationStatus.ACTIVE,
    ap_status: ApStatus = ApStatus.ACTIVE,
    ap_mac_hash: str | None = None,
) -> ApBindingBundle:
    effective_ap_mac_hash = ap_mac_hash
    if effective_ap_mac_hash is None:
        effective_ap_mac_hash = hash_mac(_SYNTHETIC_AP_MAC, _TEST_MAC_PEPPER, key_version="v1")
    return ApBindingBundle(
        tenant=TenantRecord(
            tenant_id=tenant_id,
            tenant_code=SEED_TENANT_CODE,
            status=tenant_status,
            timezone="Asia/Ho_Chi_Minh",
            locale="vi-VN",
            mac_hash_key_ref="env:SWM_MAC_HASH_PEPPER:v1",
        ),
        location=LocationRecord(
            location_id=location_id,
            tenant_id=tenant_id,
            parent_id=None,
            location_code=SEED_LOCATION_CODE,
            type=LocationType.SITE,
            timezone="Asia/Ho_Chi_Minh",
            status=location_status,
        ),
        access_point=AccessPointRecord(
            ap_id=ap_id,
            tenant_id=tenant_id,
            location_id=location_id,
            vendor_code=vendor_code,
            ap_identifier=ap_identifier,
            ap_mac_hash=effective_ap_mac_hash,
            ssid_map=SEED_SSID_MAP,
            capability_profile_json={},
            allowed_grant_hosts_json=list(allowed_hosts),
            adapter_version="0.1.0",
            status=ap_status,
            ap_groups=("lab-ap",),
        ),
    )


def _make_default_campaign(tenant_id: uuid.UUID = SEED_TENANT_ID) -> CampaignCandidateRecord:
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


def _hpe_query(
    *,
    post: str = "captive-2022.aio.cloudauth.net",
    site: str = SEED_AP_IDENTIFIER,
    mac: str = _SYNTHETIC_CLIENT_MAC,
    apmac: str = _SYNTHETIC_AP_MAC,
    ip: str = _SYNTHETIC_CLIENT_IP,
    network: str = "CTIN-Lab-DemoBasic",
    url: str = "http://captive.apple.com/hotspot-detect.html",
) -> dict[str, str]:
    return {
        "cmd": "login",
        "mac": mac,
        "network": network,
        "ip": ip,
        "apmac": apmac,
        "site": site,
        "post": post,
        "url": url,
    }


def _mock_query(
    *,
    ap: str = "mock-ap-01",
    mac: str = _SYNTHETIC_CLIENT_MAC,
    grant: str = "https://mock-grant.swm.local/grant",
    ssid: str = "CTIN-Lab-DemoBasic",
    ip: str = _SYNTHETIC_CLIENT_IP,
    apmac: str = _SYNTHETIC_AP_MAC,
) -> dict[str, str]:
    return {
        "ap": ap,
        "mac": mac,
        "grant": grant,
        "ssid": ssid,
        "ip": ip,
        "apmac": apmac,
    }


def _build_harness(
    *,
    initial_time: datetime | None = None,
    register_mock: bool = True,
    ap_bundles: Sequence[ApBindingBundle] | None = None,
    campaigns: Sequence[CampaignCandidateRecord] | None = None,
    delivery_repo: InMemoryDeliveryRepository | None = None,
) -> dict[str, Any]:
    clock = _MutableClock(initial_time or datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC))
    registry = AdapterRegistry(env=AppEnv.DEV, allow_mock=register_mock)
    hpe_adapter = HpeInstantOnAdapter(
        mac_hash_salt=_TEST_MAC_PEPPER,
        mac_hash_key_version="v1",
    )
    registry.register(hpe_adapter)
    if register_mock:
        registry.register(
            MockAdapter(
                env=AppEnv.DEV,
                mac_hash_salt=_TEST_MAC_PEPPER,
                mac_hash_key_version="v1",
            )
        )

    bundles = (
        list(ap_bundles)
        if ap_bundles is not None
        else [
            _make_ap_bundle(vendor_code=HPE_INSTANT_ON_VENDOR_CODE),
            _make_ap_bundle(
                vendor_code=MOCK_VENDOR_CODE,
                ap_identifier="mock-ap-01",
                ap_id=uuid.UUID("00000000-0000-4000-8000-000000000302"),
                allowed_hosts=["mock-grant.swm.local"],
            ),
        ]
    )
    ap_repo = _InMemoryApRepo(bundles=bundles)
    ap_registry = ApRegistry(ap_repo)

    campaign_list = list(campaigns) if campaigns is not None else [_make_default_campaign()]
    campaign_repo = _InMemoryCampaignRepo(campaign_list)
    campaign_resolver = CampaignResolver(campaign_repo)

    analytics_repo = InMemoryAnalyticsEventRepository()
    event_ingest = EventIngest(analytics_repo, clock=clock)

    repo = delivery_repo or InMemoryDeliveryRepository()
    service = PortalService(
        repository=repo,
        adapter_registry=registry,
        ap_registry=ap_registry,
        campaign_resolver=campaign_resolver,
        event_ingest=event_ingest,
        app_secret_key=_TEST_APP_SECRET,
        mac_hash_pepper=_TEST_MAC_PEPPER,
        mac_hash_key_version="v1",
        clock=clock,
    )
    return {
        "service": service,
        "repo": repo,
        "registry": registry,
        "ap_repo": ap_repo,
        "campaign_repo": campaign_repo,
        "analytics_repo": analytics_repo,
        "clock": clock,
    }


# ---------------------------------------------------------------------------
# 1. Happy Path: INIT -> RENDERED -> CONSENTED -> GRANT_INITIATED + PENDING
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_happy_path_hpe_instant_on_creates_pending_session_never_active() -> None:
    h = _build_harness()
    service: PortalService = h["service"]
    repo: InMemoryDeliveryRepository = h["repo"]
    analytics_repo: InMemoryAnalyticsEventRepository = h["analytics_repo"]

    entry = await service.enter(
        _hpe_query(),
        {"user-agent": "CaptiveNetworkSupport"},
        vendor_code=HPE_INSTANT_ON_VENDOR_CODE,
        correlation_id="corr-happy-001",
    )

    assert entry.status == PortalAttemptStatus.RENDERED
    assert entry.tenant_id == SEED_TENANT_ID
    assert entry.ap_id == SEED_AP22_ID
    assert entry.campaign_revision_id == SEED_DEFAULT_REVISION_ID
    assert entry.attempt_token
    assert entry.csrf_token
    assert repo.list_sessions() == ()

    stored_after_enter = await repo.get_attempt(entry.attempt_id)
    assert stored_after_enter is not None
    assert stored_after_enter.status == PortalAttemptStatus.RENDERED
    assert stored_after_enter.token_hash == hash_token(entry.attempt_token)
    assert "correlation_key" in stored_after_enter.entry_vendor_context_redacted
    assert stored_after_enter.entry_vendor_context_redacted["correlation_key"]
    assert "reconciliation_key" not in stored_after_enter.entry_vendor_context_redacted

    decision = await service.decide(
        PortalDecisionInput(
            attempt_id=entry.attempt_id,
            attempt_token=entry.attempt_token,
            csrf_token=entry.csrf_token,
            decision=PortalDecisionChoice.ACCEPT,
            correlation_id="corr-happy-001",
        )
    )

    assert repo.last_consent_rowcount == 1
    assert decision.status == PortalAttemptStatus.GRANT_INITIATED
    assert decision.decision == PortalDecisionChoice.ACCEPT
    assert decision.session_id is not None
    # INV-1: NEVER ACTIVE at GRANT_INITIATED
    assert decision.session_lifecycle_state == SessionLifecycleState.PENDING
    assert decision.grant_action is not None
    assert decision.grant_action.method == GrantMethod.HTML_FORM_POST
    assert decision.grant_action.target.host == "captive-2022.aio.cloudauth.net"
    assert decision.grant_action.fields["user"] == str(entry.attempt_id)
    assert decision.grant_action.fields["password"] == entry.attempt_token

    stored_after_decide = await repo.get_attempt(entry.attempt_id)
    assert stored_after_decide is not None
    assert stored_after_decide.status == PortalAttemptStatus.GRANT_INITIATED
    assert stored_after_decide.consented_at is not None
    assert stored_after_decide.grant_initiated_at is not None

    session = await repo.get_session_by_attempt_id(entry.attempt_id)
    assert session is not None
    assert session.session_id == decision.session_id
    assert session.lifecycle_state == SessionLifecycleState.PENDING
    assert session.observation_state == SessionObservationState.UNKNOWN
    assert session.started_at is None
    assert session.ended_at is None

    status_result = await service.get_status(entry.attempt_id, tenant_id=SEED_TENANT_ID)
    assert status_result.attempt_status == PortalAttemptStatus.GRANT_INITIATED
    assert status_result.session_lifecycle_state == SessionLifecycleState.PENDING
    assert status_result.connected is False

    events = analytics_repo.list_events(SEED_TENANT_ID)
    assert [e.event_type for e in events] == [
        AnalyticsEventType.PORTAL_STARTED,
        AnalyticsEventType.CONSENT_ACCEPTED,
        AnalyticsEventType.GRANT_INITIATED,
    ]
    for ev in events:
        assert ev.location_id == SEED_LOCATION_ID
        assert ev.campaign_revision_id == SEED_DEFAULT_REVISION_ID
        assert ev.ap_id == SEED_AP22_ID


@pytest.mark.asyncio
async def test_polymorphic_enter_works_for_both_hpe_and_mock_without_vendor_code() -> None:
    h = _build_harness(register_mock=True)
    service: PortalService = h["service"]

    hpe_entry = await service.enter(_hpe_query(), {})
    assert hpe_entry.ap_id == SEED_AP22_ID

    mock_entry = await service.enter(_mock_query(), {})
    assert mock_entry.ap_id == uuid.UUID("00000000-0000-4000-8000-000000000302")

    mock_decision = await service.decide(
        PortalDecisionInput(
            attempt_id=mock_entry.attempt_id,
            attempt_token=mock_entry.attempt_token,
            csrf_token=mock_entry.csrf_token,
            decision=PortalDecisionChoice.ACCEPT,
        )
    )
    assert mock_decision.status == PortalAttemptStatus.GRANT_INITIATED
    assert mock_decision.session_lifecycle_state == SessionLifecycleState.PENDING
    assert mock_decision.grant_action is not None
    assert mock_decision.grant_action.target.host == "mock-grant.swm.local"


# ---------------------------------------------------------------------------
# 2. Anti-Replay (rowcount=0 Fail-Closed) & CSRF / Invalid Token
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_replay_token_after_accept_returns_rowcount_zero_fail_closed() -> None:
    h = _build_harness()
    service: PortalService = h["service"]
    repo: InMemoryDeliveryRepository = h["repo"]

    entry = await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
    decision_input = PortalDecisionInput(
        attempt_id=entry.attempt_id,
        attempt_token=entry.attempt_token,
        csrf_token=entry.csrf_token,
        decision=PortalDecisionChoice.ACCEPT,
    )
    first = await service.decide(decision_input)
    assert first.status == PortalAttemptStatus.GRANT_INITIATED

    with pytest.raises(AttemptReplayError) as exc_info:
        await service.decide(decision_input)

    assert exc_info.value.http_status == 403
    assert exc_info.value.code == ErrorCode.TOKEN_EXPIRED
    assert repo.last_consent_rowcount == 0
    assert len(repo.list_sessions()) == 1


@pytest.mark.asyncio
async def test_concurrent_accept_only_one_wins_and_replay_is_blocked() -> None:
    h = _build_harness()
    service: PortalService = h["service"]
    repo: InMemoryDeliveryRepository = h["repo"]

    entry = await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
    decision_input = PortalDecisionInput(
        attempt_id=entry.attempt_id,
        attempt_token=entry.attempt_token,
        csrf_token=entry.csrf_token,
        decision=PortalDecisionChoice.ACCEPT,
    )

    results = await asyncio.gather(
        service.decide(decision_input),
        service.decide(decision_input),
        return_exceptions=True,
    )

    successes = [r for r in results if not isinstance(r, BaseException)]
    failures = [r for r in results if isinstance(r, BaseException)]
    assert len(successes) == 1
    assert len(failures) == 1
    assert isinstance(failures[0], AttemptReplayError)
    assert len(repo.list_sessions()) == 1


@pytest.mark.asyncio
async def test_replay_after_decline_and_wrong_token_or_csrf_fail_closed() -> None:
    h = _build_harness()
    service: PortalService = h["service"]
    repo: InMemoryDeliveryRepository = h["repo"]

    entry = await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)

    # Bad CSRF -> 403, attempt stays RENDERED
    with pytest.raises(CsrfValidationError) as csrf_exc:
        await service.decide(
            PortalDecisionInput(
                attempt_id=entry.attempt_id,
                attempt_token=entry.attempt_token,
                csrf_token="forged.signature",
                decision=PortalDecisionChoice.ACCEPT,
            )
        )
    assert csrf_exc.value.http_status == 403
    assert (await repo.get_attempt(entry.attempt_id)).status == PortalAttemptStatus.RENDERED  # type: ignore[union-attr]

    # Wrong attempt_token -> rowcount 0 -> AttemptReplayError (403)
    with pytest.raises(AttemptReplayError):
        await service.decide(
            PortalDecisionInput(
                attempt_id=entry.attempt_id,
                attempt_token="wrong-attempt-token-123456",
                csrf_token=entry.csrf_token,
                decision=PortalDecisionChoice.ACCEPT,
            )
        )
    assert repo.last_consent_rowcount == 0
    assert (await repo.get_attempt(entry.attempt_id)).status == PortalAttemptStatus.RENDERED  # type: ignore[union-attr]

    # Valid DECLINE -> DECLINED, 0 sessions
    declined = await service.decide(
        PortalDecisionInput(
            attempt_id=entry.attempt_id,
            attempt_token=entry.attempt_token,
            csrf_token=entry.csrf_token,
            decision=PortalDecisionChoice.DECLINE,
        )
    )
    assert declined.status == PortalAttemptStatus.DECLINED
    assert declined.decline_action is not None
    assert repo.list_sessions() == ()

    # Replay ACCEPT after DECLINE -> AttemptReplayError (403), still 0 sessions
    with pytest.raises(AttemptReplayError):
        await service.decide(
            PortalDecisionInput(
                attempt_id=entry.attempt_id,
                attempt_token=entry.attempt_token,
                csrf_token=entry.csrf_token,
                decision=PortalDecisionChoice.ACCEPT,
            )
        )
    assert repo.last_consent_rowcount == 0
    assert repo.list_sessions() == ()


# ---------------------------------------------------------------------------
# 3. TTL Expiration (EXPIRED)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ttl_expired_on_decide_transitions_to_expired_and_blocks() -> None:
    h = _build_harness()
    service: PortalService = h["service"]
    repo: InMemoryDeliveryRepository = h["repo"]
    analytics_repo: InMemoryAnalyticsEventRepository = h["analytics_repo"]
    clock: _MutableClock = h["clock"]

    entry = await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
    clock.advance(seconds=301)

    with pytest.raises(AttemptExpiredError) as exc_info:
        await service.decide(
            PortalDecisionInput(
                attempt_id=entry.attempt_id,
                attempt_token=entry.attempt_token,
                csrf_token=entry.csrf_token,
                decision=PortalDecisionChoice.ACCEPT,
            )
        )

    assert exc_info.value.http_status == 403
    assert exc_info.value.code == ErrorCode.TOKEN_EXPIRED
    assert repo.last_consent_rowcount == 0
    assert repo.list_sessions() == ()
    stored = await repo.get_attempt(entry.attempt_id)
    assert stored is not None
    assert stored.status == PortalAttemptStatus.EXPIRED
    assert any(
        e.event_type == AnalyticsEventType.EXPIRED
        for e in analytics_repo.list_events(SEED_TENANT_ID)
    )


@pytest.mark.asyncio
async def test_get_status_lazily_expires_past_ttl_attempt() -> None:
    h = _build_harness()
    service: PortalService = h["service"]
    clock: _MutableClock = h["clock"]

    entry = await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
    clock.advance(seconds=300)  # boundary: expires_at <= now

    status = await service.get_status(entry.attempt_id)
    assert status.attempt_status == PortalAttemptStatus.EXPIRED
    assert status.connected is False


# ---------------------------------------------------------------------------
# 4. Fail-Closed Paths in enter(), decide(), and get_status()
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_enter_fail_closed_on_invalid_params_spoof_host_missing_campaign() -> None:
    h = _build_harness()
    service: PortalService = h["service"]
    repo: InMemoryDeliveryRepository = h["repo"]
    ap_repo: _InMemoryApRepo = h["ap_repo"]
    campaign_repo: _InMemoryCampaignRepo = h["campaign_repo"]

    # Missing entry param -> 400
    with pytest.raises(AdapterValidationError):
        await service.enter({"cmd": "login"}, {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)

    # Non-allowlisted grant host -> 403
    with pytest.raises(InvalidGrantTargetError) as grant_exc:
        await service.enter(
            _hpe_query(post="evil.attacker.example"),
            {},
            vendor_code=HPE_INSTANT_ON_VENDOR_CODE,
        )
    assert grant_exc.value.http_status == 403

    # Unknown AP binding -> 403 (even if client passes spoofed tenant_id in query)
    with pytest.raises(ApBindingNotFoundError) as nms_exc:
        await service.enter(
            {**_hpe_query(site="unknown-ap"), "tenant_id": str(SEED_TENANT_ID)},
            {},
            vendor_code=HPE_INSTANT_ON_VENDOR_CODE,
        )
    assert nms_exc.value.http_status == 403

    # Inactive AP -> 403
    ap_repo.set_bundles([_make_ap_bundle(ap_status=ApStatus.MAINTENANCE)])
    with pytest.raises(ApBindingInactiveError):
        await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)

    # Restore active AP, remove campaign -> DefaultCampaignMissingError (503)
    ap_repo.set_bundles([_make_ap_bundle()])
    campaign_repo.set_candidates([])
    with pytest.raises(DefaultCampaignMissingError) as camp_exc:
        await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
    assert camp_exc.value.http_status == 503
    assert repo.list_attempts() == ()


@pytest.mark.asyncio
async def test_decide_transitions_to_error_when_grant_or_db_fails() -> None:
    h = _build_harness()
    service: PortalService = h["service"]
    repo: InMemoryDeliveryRepository = h["repo"]

    # Case A: session insert fails -> CONSENTED -> ERROR, 0 sessions
    entry1 = await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
    repo.fail_next_grant_session = FailClosedError("Simulated DB failure")
    with pytest.raises(FailClosedError):
        await service.decide(
            PortalDecisionInput(
                attempt_id=entry1.attempt_id,
                attempt_token=entry1.attempt_token,
                csrf_token=entry1.csrf_token,
                decision=PortalDecisionChoice.ACCEPT,
            )
        )
    assert (await repo.get_attempt(entry1.attempt_id)).status == PortalAttemptStatus.ERROR  # type: ignore[union-attr]
    assert repo.list_sessions() == ()

    # Case B: grant host removed from AP allowlist between enter() and decide() -> ERROR, 0 sessions
    entry2 = await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
    h["ap_repo"].set_bundles([_make_ap_bundle(allowed_hosts=["other-host.example.com"])])
    with pytest.raises(InvalidGrantTargetError):
        await service.decide(
            PortalDecisionInput(
                attempt_id=entry2.attempt_id,
                attempt_token=entry2.attempt_token,
                csrf_token=entry2.csrf_token,
                decision=PortalDecisionChoice.ACCEPT,
            )
        )
    assert (await repo.get_attempt(entry2.attempt_id)).status == PortalAttemptStatus.ERROR  # type: ignore[union-attr]
    assert repo.list_sessions() == ()


@pytest.mark.asyncio
async def test_unsupported_tier1_capability_is_rejected_fail_closed() -> None:
    class _BrokenAdapter(BaseVendorAdapter):
        def capabilities(self) -> AdapterCapabilityMatrix:
            t1 = dict.fromkeys(TIER1_CAPABILITY_KEYS, CapabilityState.SUPPORTED)
            t1["build_grant_action"] = CapabilityState.UNSUPPORTED
            return AdapterCapabilityMatrix(
                vendor_code="broken_vendor",
                adapter_version="0.1.0",
                tier1=t1,
                tier2=dict.fromkeys(TIER2_CAPABILITY_KEYS, CapabilityState.UNSUPPORTED),
                grant_methods=[GrantMethod.HTTP_REDIRECT],
            )

        def parse_entry_request(self, query: Any, headers: Any) -> EntryContext:
            raise AdapterValidationError("unused")

        def validate_grant_target(self, ctx: Any, allowed_hosts: Any) -> ValidatedGrantTarget:
            raise AdapterIntegrationError("unused")

        def build_grant_action(self, ctx: Any, target: Any, attempt_ref: str) -> GrantAction:
            raise AdapterIntegrationError("unused")

        def build_decline_action(self, ctx: Any) -> DeclineAction:
            raise AdapterIntegrationError("unused")

        def extract_reconciliation_keys(self, ctx: Any) -> ReconciliationKeys:
            raise AdapterIntegrationError("unused")

    h = _build_harness()
    h["registry"].register(_BrokenAdapter())
    service: PortalService = h["service"]

    with pytest.raises(AdapterNotSupportedError) as exc_info:
        await service.enter({}, {}, vendor_code="broken_vendor")
    assert exc_info.value.http_status == 501


@pytest.mark.asyncio
async def test_get_status_enforces_inv1_and_tenant_isolation() -> None:
    h = _build_harness()
    service: PortalService = h["service"]
    repo: InMemoryDeliveryRepository = h["repo"]

    entry = await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
    await service.decide(
        PortalDecisionInput(
            attempt_id=entry.attempt_id,
            attempt_token=entry.attempt_token,
            csrf_token=entry.csrf_token,
            decision=PortalDecisionChoice.ACCEPT,
        )
    )

    # Cross-tenant or bad token hides existence (404)
    with pytest.raises(AttemptNotFoundError):
        await service.get_status(entry.attempt_id, tenant_id=uuid.uuid4())
    with pytest.raises(AttemptNotFoundError):
        await service.get_status(entry.attempt_id, attempt_token="wrong-token")

    # PENDING -> connected=False
    pending_status = await service.get_status(
        entry.attempt_id, tenant_id=SEED_TENANT_ID, attempt_token=entry.attempt_token
    )
    assert pending_status.connected is False

    # Simulate AAA Accounting Start -> ACTIVE -> connected=True
    session = await repo.get_session_by_attempt_id(entry.attempt_id)
    assert session is not None
    now = h["clock"]()
    repo.update_session_for_test(
        entry.attempt_id,
        session.model_copy(
            update={
                "lifecycle_state": SessionLifecycleState.ACTIVE,
                "observation_state": SessionObservationState.FRESH,
                "started_at": now,
                "last_observed_at": now,
            }
        ),
    )
    active_status = await service.get_status(entry.attempt_id, tenant_id=SEED_TENANT_ID)
    assert active_status.connected is True
    assert active_status.session_lifecycle_state == SessionLifecycleState.ACTIVE


# ---------------------------------------------------------------------------
# 5. State Machine Matrix & SQLAlchemy Repository Statement Verification
# ---------------------------------------------------------------------------


def test_portal_attempt_state_machine_matrix() -> None:
    for source in PortalAttemptStatus:
        allowed = PORTAL_ATTEMPT_ALLOWED_TRANSITIONS[source]
        for target in PortalAttemptStatus:
            if target in allowed:
                assert can_transition(source, target) is True
                assert_transition(source, target)
            else:
                assert can_transition(source, target) is False
                with pytest.raises(InvalidStateTransitionError):
                    assert_transition(source, target)

    assert is_terminal(PortalAttemptStatus.GRANT_INITIATED) is True
    assert is_terminal(PortalAttemptStatus.DECLINED) is True
    assert is_terminal(PortalAttemptStatus.EXPIRED) is True
    assert is_terminal(PortalAttemptStatus.ERROR) is True
    assert is_terminal(PortalAttemptStatus.RENDERED) is False


def test_sqlalchemy_atomic_update_compiles_with_required_where_clauses() -> None:
    attempt_id = uuid.uuid4()
    token_hash = "a" * 64
    stmt = SqlAlchemyDeliveryRepository.build_atomic_consent_update(attempt_id, token_hash)
    compiled = str(
        stmt.compile(
            dialect=postgresql.dialect(),  # type: ignore[no-untyped-call]
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "UPDATE portal_attempts" in compiled
    assert "status = 'RENDERED'" in compiled
    assert "expires_at > now()" in compiled
    assert "SET status='CONSENTED'" in compiled


@pytest.mark.asyncio
async def test_sqlalchemy_repository_wraps_db_errors_fail_closed() -> None:
    mock_session = AsyncMock()
    mock_session.execute.side_effect = OperationalError("stmt", {}, Exception("db down"))
    sa_repo = SqlAlchemyDeliveryRepository(mock_session)

    with pytest.raises(FailClosedError):
        await sa_repo.atomic_transition_to_consented(
            uuid.uuid4(), "a" * 64, datetime(2026, 12, 17, tzinfo=UTC)
        )


@pytest.mark.asyncio
async def test_sqlalchemy_initiate_grant_rejects_non_pending_session() -> None:
    mock_session = AsyncMock()
    sa_repo = SqlAlchemyDeliveryRepository(mock_session)
    now = datetime(2026, 12, 17, tzinfo=UTC)
    active_session = NetworkSessionRecord(
        session_id=uuid.uuid4(),
        tenant_id=SEED_TENANT_ID,
        attempt_id=uuid.uuid4(),
        ap_id=SEED_AP22_ID,
        lifecycle_state=SessionLifecycleState.ACTIVE,
        started_at=now,
        created_at=now,
        updated_at=now,
    )
    with pytest.raises(FailClosedError):
        await sa_repo.initiate_grant_and_create_pending_session(
            active_session.attempt_id,
            SEED_TENANT_ID,
            now,
            active_session,
        )
    mock_session.begin_nested.assert_not_called()


# ---------------------------------------------------------------------------
# 6. Privacy (INV-4) & Zero Vendor Branching (INV-5)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_raw_mac_ip_or_token_in_storage_logs_or_analytics() -> None:
    log_stream = io.StringIO()
    configure_logging(level="DEBUG", stream=log_stream)
    try:
        h = _build_harness()
        service: PortalService = h["service"]
        repo: InMemoryDeliveryRepository = h["repo"]
        analytics_repo: InMemoryAnalyticsEventRepository = h["analytics_repo"]

        entry = await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
        await service.decide(
            PortalDecisionInput(
                attempt_id=entry.attempt_id,
                attempt_token=entry.attempt_token,
                csrf_token=entry.csrf_token,
                decision=PortalDecisionChoice.ACCEPT,
            )
        )

        attempt = await repo.get_attempt(entry.attempt_id)
        assert attempt is not None
        serialized_ctx = json.dumps(attempt.entry_vendor_context_redacted)
        for sensitive in (
            _SYNTHETIC_CLIENT_MAC,
            _SYNTHETIC_AP_MAC,
            _SYNTHETIC_CLIENT_IP,
            entry.attempt_token,
            entry.csrf_token,
            "hotspot-detect.html",
        ):
            assert sensitive not in serialized_ctx
            assert sensitive not in log_stream.getvalue()
            for ev in analytics_repo.list_events(SEED_TENANT_ID):
                assert sensitive not in json.dumps(ev.payload)

        assert entry.attempt_token not in repr(entry)
        assert entry.csrf_token not in repr(entry)
    finally:
        logging.getLogger("swm").handlers.clear()


def test_delivery_module_has_zero_vendor_branching_inv5() -> None:
    delivery_dir = (
        Path(__file__).resolve().parents[2] / "backend" / "src" / "swm" / "modules" / "delivery"
    )
    py_files = sorted(delivery_dir.glob("*.py"))
    assert py_files

    forbidden_terms = ("hpe_instant_on", "aruba", "meraki", "unifi", "omada", "mikrotik")
    for py_file in py_files:
        source = py_file.read_text(encoding="utf-8")
        lowered = source.lower()
        for term in forbidden_terms:
            assert term not in lowered, f"Forbidden vendor literal {term!r} found in {py_file}"

        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.If):
                test_src = ast.unparse(node.test).lower()
                assert "vendor" not in test_src or (
                    "vendor_code" in test_src and "==" not in test_src
                ), f"Vendor branching detected in {py_file}: {test_src}"


# ---------------------------------------------------------------------------
# 7. Audit-Hardening Regression Tests (CP1-10)
# ---------------------------------------------------------------------------


def test_decision_input_normalizes_lowercase_and_uppercase_choices() -> None:
    aid = uuid.uuid4()
    low_accept = PortalDecisionInput(
        attempt_id=aid,
        attempt_token="tok-123456",
        csrf_token="nonce.sig",
        decision="accept",  # type: ignore[arg-type]
    )
    low_decline = PortalDecisionInput(
        attempt_id=aid,
        attempt_token="tok-123456",
        csrf_token="nonce.sig",
        decision=" decline ",  # type: ignore[arg-type]
    )
    assert low_accept.decision == PortalDecisionChoice.ACCEPT
    assert low_decline.decision == PortalDecisionChoice.DECLINE


@pytest.mark.asyncio
async def test_clock_skew_expired_attempt_and_non_expired_replay_guard() -> None:
    class _DbClockSkewRepo(InMemoryDeliveryRepository):
        def __init__(self, *, db_reports_expired: bool) -> None:
            super().__init__()
            self._db_reports_expired = db_reports_expired

        async def atomic_transition_to_consented(
            self, attempt_id: uuid.UUID, token_hash: str, now: datetime
        ) -> Any:
            _ = (attempt_id, token_hash, now)
            self.last_consent_rowcount = 0
            return AtomicAttemptUpdateResult(rowcount=0, attempt=None)

        async def atomic_mark_expired(self, attempt_id: uuid.UUID, now: datetime) -> Any:
            _ = now
            if not self._db_reports_expired:
                return AtomicAttemptUpdateResult(rowcount=0, attempt=None)
            existing = self._attempts[attempt_id]
            updated = existing.model_copy(update={"status": PortalAttemptStatus.EXPIRED})
            self._attempts[attempt_id] = updated
            return AtomicAttemptUpdateResult(rowcount=1, attempt=updated)

    # Case A: Python clock is before expires_at, but DB clock says expired -> AttemptExpiredError
    repo_exp = _DbClockSkewRepo(db_reports_expired=True)
    h_exp = _build_harness(delivery_repo=repo_exp)
    svc_exp: PortalService = h_exp["service"]
    entry_exp = await svc_exp.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)

    with pytest.raises(AttemptExpiredError):
        await svc_exp.decide(
            PortalDecisionInput(
                attempt_id=entry_exp.attempt_id,
                attempt_token=entry_exp.attempt_token,
                csrf_token=entry_exp.csrf_token,
                decision=PortalDecisionChoice.ACCEPT,
            )
        )
    stored_exp = await repo_exp.get_attempt(entry_exp.attempt_id)
    assert stored_exp is not None and stored_exp.status == PortalAttemptStatus.EXPIRED

    # Case B: DB atomic_mark_expired returns 0 and attempt stays RENDERED -> AttemptReplayError
    # without falsely emitting EXPIRED.
    repo_rep = _DbClockSkewRepo(db_reports_expired=False)
    h_rep = _build_harness(delivery_repo=repo_rep)
    svc_rep: PortalService = h_rep["service"]
    analytics_rep: InMemoryAnalyticsEventRepository = h_rep["analytics_repo"]
    entry_rep = await svc_rep.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)

    with pytest.raises(AttemptReplayError):
        await svc_rep.decide(
            PortalDecisionInput(
                attempt_id=entry_rep.attempt_id,
                attempt_token=entry_rep.attempt_token,
                csrf_token=entry_rep.csrf_token,
                decision=PortalDecisionChoice.ACCEPT,
            )
        )
    assert not any(
        e.event_type == AnalyticsEventType.EXPIRED
        for e in analytics_rep.list_events(SEED_TENANT_ID)
    )


@pytest.mark.asyncio
async def test_decline_branch_checks_ap_ownership_and_wraps_analytics_error() -> None:
    h = _build_harness()
    service: PortalService = h["service"]
    ap_repo: _InMemoryApRepo = h["ap_repo"]

    entry = await service.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
    # Swap AP binding to another tenant_id/ap_id before DECLINE -> ApBindingSpoofError
    ap_repo.set_bundles(
        [
            _make_ap_bundle(
                tenant_id=uuid.uuid4(),
                location_id=uuid.uuid4(),
                ap_id=uuid.uuid4(),
            )
        ]
    )
    with pytest.raises(ApBindingSpoofError):
        await service.decide(
            PortalDecisionInput(
                attempt_id=entry.attempt_id,
                attempt_token=entry.attempt_token,
                csrf_token=entry.csrf_token,
                decision=PortalDecisionChoice.DECLINE,
            )
        )

    # Unexpected analytics failure on DECLINE -> FailClosedError
    h2 = _build_harness()
    service2: PortalService = h2["service"]
    entry2 = await service2.enter(_hpe_query(), {}, vendor_code=HPE_INSTANT_ON_VENDOR_CODE)
    service2._event_ingest.record = AsyncMock(  # type: ignore[method-assign]
        side_effect=RuntimeError("analytics down")
    )
    with pytest.raises(FailClosedError):
        await service2.decide(
            PortalDecisionInput(
                attempt_id=entry2.attempt_id,
                attempt_token=entry2.attempt_token,
                csrf_token=entry2.csrf_token,
                decision=PortalDecisionChoice.DECLINE,
            )
        )
