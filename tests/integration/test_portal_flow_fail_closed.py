"""CP1-16 integration tests: full-stack Portal flow, Fail-Closed (TC-CP1-04..06), and INV-1..5.

* Always-run HTTP integration tests exercise the real FastAPI app, middleware, Jinja2 SSR
  templates, PortalService state machine, ApRegistry, CampaignResolver, EventIngest,
  AccountingIngest, AdapterRegistry, and HpeInstantOnAdapter over in-memory repositories.
* Live PostgreSQL 16 tests (``@live_pg``) run end-to-end against ``alembic upgrade head``
  (``m001_cp1_foundation`` + synthetic seed) using ``SWM_TEST_DATABASE_URL`` pointing at a
  dedicated empty database whose name contains ``test``.
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from swm.adapters.base import (
    EntryContext,
    GrantAction,
    ValidatedGrantTarget,
)
from swm.adapters.errors import AdapterIntegrationError, AdapterUnreachableError
from swm.adapters.hpe_instant_on import DEFAULT_ALLOWED_GRANT_HOSTS, HpeInstantOnAdapter
from swm.adapters.registry import AdapterRegistry
from swm.config import AppEnv, Settings
from swm.core.crypto import hash_mac
from swm.db.enums import (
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
    SEED_AP_MAC_HASH,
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
from swm.db.session import create_async_engine_from_url, normalize_async_database_url
from swm.main import create_app
from swm.modules.aaa import (
    AccountingIngest,
    InMemoryAaaRepository,
    SessionReconciliationRecord,
)
from swm.modules.aaa import NetworkSessionRecord as AaaNetworkSessionRecord
from swm.modules.analytics import EventIngest, InMemoryAnalyticsEventRepository
from swm.modules.cms import CampaignCandidateRecord, CampaignResolver
from swm.modules.delivery import InMemoryDeliveryRepository, PortalService
from swm.modules.nms import (
    AccessPointRecord,
    ApBindingBundle,
    ApRegistry,
    LocationRecord,
    TenantRecord,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"

_TEST_APP_SECRET = "test-app-secret-key-at-least-32-bytes-long"
_TEST_CSRF_SECRET = "test-csrf-secret-key-at-least-32-bytes-long"
_TEST_MAC_PEPPER = "test-mac-hash-pepper-at-least-32-bytes-long"
_TEST_AAA_TOKEN = "test-internal-aaa-token-at-least-32-bytes-long"
_SYNTHETIC_CLIENT_MAC = "02:11:22:33:44:55"
_SYNTHETIC_AP_MAC = "02:AA:BB:CC:DD:EE"
_SYNTHETIC_CLIENT_IP = "198.51.100.42"
_HIDDEN_INPUT_RE = re.compile(r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"')


class _MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.now = initial

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: Any) -> datetime:
        self.now = self.now + timedelta(**kwargs)
        return self.now


class _InMemoryApRepo:
    def __init__(self, bundles: Sequence[ApBindingBundle]) -> None:
        self._bundles = list(bundles)

    async def find_by_vendor_and_identifier(
        self, vendor_code: str, ap_identifier: str
    ) -> Sequence[ApBindingBundle]:
        return [
            bundle
            for bundle in self._bundles
            if bundle.access_point.vendor_code.lower() == vendor_code.lower()
            and bundle.access_point.ap_identifier == ap_identifier
        ]

    async def get_location_ancestors(
        self, tenant_id: uuid.UUID, location_id: uuid.UUID
    ) -> Sequence[LocationRecord]:
        return []


class _InMemoryCampaignRepo:
    def __init__(self, candidates: Sequence[CampaignCandidateRecord]) -> None:
        self._candidates = list(candidates)

    async def list_active_candidates(
        self, tenant_id: uuid.UUID
    ) -> Sequence[CampaignCandidateRecord]:
        return [c for c in self._candidates if c.tenant_id == tenant_id]


class _FailingApRepo:
    async def find_by_vendor_and_identifier(
        self, vendor_code: str, ap_identifier: str
    ) -> Sequence[ApBindingBundle]:
        _ = (vendor_code, ap_identifier)
        raise OperationalError("SELECT 1", {}, Exception("simulated database outage"))

    async def get_location_ancestors(
        self, tenant_id: uuid.UUID, location_id: uuid.UUID
    ) -> Sequence[LocationRecord]:
        _ = (tenant_id, location_id)
        raise OperationalError("SELECT 1", {}, Exception("simulated database outage"))


class _FailingDeliveryRepo(InMemoryDeliveryRepository):
    def __init__(self, *, fail_on_consume: bool = False) -> None:
        super().__init__()
        self._fail_on_consume = fail_on_consume

    async def atomic_transition_to_consented(
        self,
        attempt_id: uuid.UUID,
        token_hash: str,
        now: datetime,
    ) -> Any:
        if self._fail_on_consume:
            raise OperationalError("UPDATE", {}, Exception("simulated database outage"))
        return await super().atomic_transition_to_consented(
            attempt_id=attempt_id,
            token_hash=token_hash,
            now=now,
        )


class _FailingGrantAdapter(HpeInstantOnAdapter):
    def __init__(self, exc: Exception, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._exc = exc

    def build_grant_action(
        self, ctx: EntryContext, target: ValidatedGrantTarget, attempt_ref: str
    ) -> GrantAction:
        _ = (ctx, target, attempt_ref)
        raise self._exc


def _make_dev_settings() -> Settings:
    return Settings(
        env=AppEnv.DEV,
        database_url=SecretStr("postgresql+asyncpg://swm:pass@localhost:5432/swm_test"),
        app_secret_key=SecretStr(_TEST_APP_SECRET),
        csrf_secret_key=SecretStr(_TEST_CSRF_SECRET),
        mac_hash_pepper=SecretStr(_TEST_MAC_PEPPER),
        pii_encryption_key=SecretStr(base64.urlsafe_b64encode(b"B" * 32).decode("ascii")),
        allow_mock_adapter=False,
    )


def _hpe_query(**overrides: str) -> dict[str, str]:
    params = {
        "cmd": "login",
        "mac": _SYNTHETIC_CLIENT_MAC,
        "network": "CTIN-Lab-DemoBasic",
        "ip": _SYNTHETIC_CLIENT_IP,
        "apmac": _SYNTHETIC_AP_MAC,
        "site": SEED_AP_IDENTIFIER,
        "post": "captive-2022.aio.cloudauth.net",
        "url": "http://captive.apple.com/hotspot-detect.html",
    }
    params.update(overrides)
    return params


def _extract_hidden_inputs(html: str) -> dict[str, str]:
    return {match.group(1): match.group(2) for match in _HIDDEN_INPUT_RE.finditer(html)}


def _default_ap_bundle() -> ApBindingBundle:
    ap_mac_hash = hash_mac(_SYNTHETIC_AP_MAC, _TEST_MAC_PEPPER, key_version="v1")
    return ApBindingBundle(
        tenant=TenantRecord(
            tenant_id=SEED_TENANT_ID,
            tenant_code=SEED_TENANT_CODE,
            status=TenantStatus.ACTIVE,
            timezone="Asia/Ho_Chi_Minh",
            locale="vi-VN",
            mac_hash_key_ref="env:SWM_MAC_HASH_PEPPER:v1",
        ),
        location=LocationRecord(
            location_id=SEED_LOCATION_ID,
            tenant_id=SEED_TENANT_ID,
            parent_id=None,
            location_code=SEED_LOCATION_CODE,
            type=LocationType.SITE,
            timezone="Asia/Ho_Chi_Minh",
            status=LocationStatus.ACTIVE,
        ),
        access_point=AccessPointRecord(
            ap_id=SEED_AP22_ID,
            tenant_id=SEED_TENANT_ID,
            location_id=SEED_LOCATION_ID,
            vendor_code=SEED_AP_VENDOR_CODE,
            ap_identifier=SEED_AP_IDENTIFIER,
            ap_mac_hash=ap_mac_hash,
            ssid_map=SEED_SSID_MAP,
            capability_profile_json={},
            allowed_grant_hosts_json=list(DEFAULT_ALLOWED_GRANT_HOSTS),
            adapter_version="0.1.0",
            status=ApStatus.ACTIVE,
            ap_groups=("lab-ap",),
        ),
    )


def _default_campaign_candidate() -> CampaignCandidateRecord:
    return CampaignCandidateRecord(
        tenant_id=SEED_TENANT_ID,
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


def _build_harness(
    *,
    db_ready: bool = True,
    ap_repo: Any | None = None,
    delivery_repo: InMemoryDeliveryRepository | None = None,
    adapter_override: HpeInstantOnAdapter | None = None,
) -> dict[str, Any]:
    clock = _MutableClock(datetime.now(UTC).replace(microsecond=0))
    settings = _make_dev_settings()
    registry = AdapterRegistry.from_settings(settings)
    registry.register(adapter_override or HpeInstantOnAdapter.from_settings(settings))

    resolved_delivery_repo = delivery_repo or InMemoryDeliveryRepository()
    analytics_repo = InMemoryAnalyticsEventRepository()
    event_ingest = EventIngest(analytics_repo, clock=clock)
    aaa_repo = InMemoryAaaRepository()
    aaa_ingest = AccountingIngest(aaa_repo, event_ingest, clock=clock)

    portal_service = PortalService.from_settings(
        settings,
        repository=resolved_delivery_repo,
        adapter_registry=registry,
        ap_registry=ApRegistry(ap_repo or _InMemoryApRepo([_default_ap_bundle()])),
        campaign_resolver=CampaignResolver(_InMemoryCampaignRepo([_default_campaign_candidate()])),
        event_ingest=event_ingest,
        clock=clock,
    )

    async def _db_health() -> bool:
        return db_ready

    async def _lookup_attempt(attempt_id: uuid.UUID) -> Any:
        return await resolved_delivery_repo.get_attempt(attempt_id)

    async def _resolve_tenant(_payload: Mapping[str, Any]) -> uuid.UUID:
        return SEED_TENANT_ID

    app = create_app(
        settings,
        adapter_registry=registry,
        internal_aaa_token=_TEST_AAA_TOKEN,
        manage_db_lifecycle=False,
        db_health_check=_db_health,
        portal_service_provider=lambda: portal_service,
        aaa_ingest_provider=lambda: aaa_ingest,
        event_ingest_provider=lambda: event_ingest,
        attempt_lookup_provider=_lookup_attempt,
        aaa_tenant_resolver=_resolve_tenant,
    )
    return {
        "settings": settings,
        "client": TestClient(app, raise_server_exceptions=False),
        "clock": clock,
        "delivery_repo": resolved_delivery_repo,
        "analytics_repo": analytics_repo,
        "aaa_repo": aaa_repo,
    }


def _seed_aaa_session_from_accept(
    harness: dict[str, Any],
    *,
    attempt_id: uuid.UUID,
    session_id: uuid.UUID,
) -> None:
    now: datetime = harness["clock"]()
    harness["aaa_repo"].add_session(
        SessionReconciliationRecord(
            session=AaaNetworkSessionRecord(
                session_id=session_id,
                tenant_id=SEED_TENANT_ID,
                attempt_id=attempt_id,
                ap_id=SEED_AP22_ID,
                lifecycle_state=SessionLifecycleState.PENDING,
                observation_state=SessionObservationState.UNKNOWN,
                created_at=now,
                updated_at=now,
            ),
            location_id=SEED_LOCATION_ID,
            campaign_revision_id=SEED_DEFAULT_REVISION_ID,
            correlation_id="corr-cp1-16",
        )
    )


# ---------------------------------------------------------------------------
# Always-run full-stack HTTP integration tests (in-memory repositories)
# ---------------------------------------------------------------------------


def test_tc_cp1_04_decline_flow_fail_closed() -> None:
    h = _build_harness()
    client: TestClient = h["client"]

    # HTML decline flow
    entry_html = client.get("/portal", params=_hpe_query())
    assert entry_html.status_code == 200
    hidden_html = _extract_hidden_inputs(entry_html.text)

    decline_html = client.post(
        "/portal/decision",
        data={
            "attempt_id": hidden_html["attempt_id"],
            "attempt_token": hidden_html["attempt_token"],
            "csrf_token": hidden_html["csrf_token"],
            "decision": "DECLINE",
        },
        headers={"Accept": "text/html"},
    )
    assert decline_html.status_code == 200
    assert "swm-grant-form" not in decline_html.text

    status_html = client.get(
        f"/portal/status/{hidden_html['attempt_id']}",
        headers={"X-Attempt-Token": hidden_html["attempt_token"]},
    )
    assert status_html.status_code == 200
    assert status_html.json()["attempt_status"] == PortalAttemptStatus.DECLINED.value
    assert status_html.json()["connected"] is False
    assert status_html.json()["session_id"] is None

    # JSON decline flow
    entry_json = client.get("/portal", params=_hpe_query())
    assert entry_json.status_code == 200
    hidden_json = _extract_hidden_inputs(entry_json.text)

    decline_json = client.post(
        "/portal/decision",
        json={
            "attempt_id": hidden_json["attempt_id"],
            "attempt_token": hidden_json["attempt_token"],
            "csrf_token": hidden_json["csrf_token"],
            "decision": "DECLINE",
        },
        headers={"Accept": "application/json"},
    )
    assert decline_json.status_code == 200
    assert decline_json.json()["status"] == PortalAttemptStatus.DECLINED.value
    assert decline_json.json()["decision"] == "DECLINE"

    assert len(h["delivery_repo"].list_sessions()) == 0
    declined_events = [
        ev
        for ev in h["analytics_repo"]._events.values()
        if ev.event_type == AnalyticsEventType.CONSENT_DECLINED
    ]
    assert len(declined_events) == 2


def test_tc_cp1_05_expired_token_returns_403_fail_closed() -> None:
    h = _build_harness()
    client: TestClient = h["client"]
    settings: Settings = h["settings"]

    # JSON expiry check
    entry = client.get("/portal", params=_hpe_query())
    assert entry.status_code == 200
    hidden = _extract_hidden_inputs(entry.text)

    h["clock"].advance(seconds=settings.attempt_token_ttl_seconds + 5)

    expired_json = client.post(
        "/portal/decision",
        json={
            "attempt_id": hidden["attempt_id"],
            "attempt_token": hidden["attempt_token"],
            "csrf_token": hidden["csrf_token"],
            "decision": "ACCEPT",
        },
        headers={"Accept": "application/json"},
    )
    assert expired_json.status_code == 403
    assert expired_json.json()["error"]["code"] == "TOKEN_EXPIRED"

    # Client event beacon also rejected with 403 TOKEN_EXPIRED
    event_res = client.post(
        "/portal/event",
        json={
            "attempt_id": hidden["attempt_id"],
            "attempt_token": hidden["attempt_token"],
            "event_id": "evt-after-expiry",
            "event_type": "CLICK",
        },
    )
    assert event_res.status_code == 403
    assert event_res.json()["error"]["code"] == "TOKEN_EXPIRED"

    # HTML expiry check
    entry2 = client.get("/portal", params=_hpe_query())
    assert entry2.status_code == 200
    hidden2 = _extract_hidden_inputs(entry2.text)
    h["clock"].advance(seconds=settings.attempt_token_ttl_seconds + 5)

    expired_html = client.post(
        "/portal/decision",
        data={
            "attempt_id": hidden2["attempt_id"],
            "attempt_token": hidden2["attempt_token"],
            "csrf_token": hidden2["csrf_token"],
            "decision": "ACCEPT",
        },
        headers={"Accept": "text/html"},
    )
    assert expired_html.status_code == 403
    assert "TOKEN_EXPIRED" in expired_html.text

    status_res = client.get(
        f"/portal/status/{hidden2['attempt_id']}",
        headers={"X-Attempt-Token": hidden2["attempt_token"]},
    )
    assert status_res.status_code == 200
    assert status_res.json()["attempt_status"] == PortalAttemptStatus.EXPIRED.value
    assert status_res.json()["connected"] is False
    assert len(h["delivery_repo"].list_sessions()) == 0


def test_tc_cp1_06_replay_token_atomic_rowcount_zero_fail_closed() -> None:
    h = _build_harness()
    client: TestClient = h["client"]

    entry = client.get("/portal", params=_hpe_query())
    assert entry.status_code == 200
    hidden = _extract_hidden_inputs(entry.text)

    first_accept = client.post(
        "/portal/decision",
        data={
            "attempt_id": hidden["attempt_id"],
            "attempt_token": hidden["attempt_token"],
            "csrf_token": hidden["csrf_token"],
            "decision": "ACCEPT",
        },
        headers={"Accept": "text/html"},
    )
    assert first_accept.status_code == 200
    assert "swm-grant-form" in first_accept.text
    assert (
        "form-action 'self' https://captive-2022.aio.cloudauth.net"
        in first_accept.headers["Content-Security-Policy"]
    )

    # INV-1: GRANT_INITIATED leaves network session PENDING, connected=False
    status_res = client.get(
        f"/portal/status/{hidden['attempt_id']}",
        headers={"X-Attempt-Token": hidden["attempt_token"]},
    )
    assert status_res.status_code == 200
    body = status_res.json()
    assert body["attempt_status"] == PortalAttemptStatus.GRANT_INITIATED.value
    assert body["session_lifecycle_state"] == SessionLifecycleState.PENDING.value
    assert body["connected"] is False

    # Second submission with identical tokens fails closed (rowcount=0)
    replay_res = client.post(
        "/portal/decision",
        json={
            "attempt_id": hidden["attempt_id"],
            "attempt_token": hidden["attempt_token"],
            "csrf_token": hidden["csrf_token"],
            "decision": "ACCEPT",
        },
        headers={"Accept": "application/json"},
    )
    assert replay_res.status_code == 403
    assert replay_res.json()["error"]["code"] == "TOKEN_EXPIRED"
    assert len(h["delivery_repo"].list_sessions()) == 1


@pytest.mark.parametrize(
    "bad_post",
    [
        "evil.example.net",
        "http://captive-2022.aio.cloudauth.net/cgi-bin/login",
        "https://captive-2022.aio.cloudauth.net:8443/cgi-bin/login",
    ],
)
def test_open_redirect_and_untrusted_grant_host_blocked_403(bad_post: str) -> None:
    h = _build_harness()
    client: TestClient = h["client"]

    res = client.get(
        "/portal",
        params=_hpe_query(post=bad_post),
        headers={"Accept": "application/json"},
    )
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "FORBIDDEN"
    assert len(h["delivery_repo"].list_sessions()) == 0


def test_client_spoofed_tenant_id_is_ignored_in_favor_of_server_binding() -> None:
    h = _build_harness()
    client: TestClient = h["client"]
    spoofed_tenant = str(uuid.uuid4())

    entry = client.get(
        "/portal",
        params=_hpe_query(tenant_id=spoofed_tenant),
    )
    assert entry.status_code == 200
    hidden = _extract_hidden_inputs(entry.text)
    attempt = h["delivery_repo"]._attempts[uuid.UUID(hidden["attempt_id"])]
    assert attempt.tenant_id == SEED_TENANT_ID
    assert str(attempt.tenant_id) != spoofed_tenant


@pytest.mark.parametrize(
    "adapter_error",
    [
        AdapterIntegrationError("simulated vendor timeout"),
        AdapterUnreachableError("simulated vendor unreachable"),
    ],
)
def test_db_and_adapter_failures_return_503_fail_closed(adapter_error: Exception) -> None:
    # 1. /readyz reports 503 when DB is down
    h_down = _build_harness(db_ready=False)
    ready_res = h_down["client"].get("/readyz")
    assert ready_res.status_code == 503
    assert ready_res.json()["error"]["code"] == "FAIL_CLOSED"
    assert "postgres" not in ready_res.text.lower()

    # 2. DB error on /portal entry returns 503 without leaking internals
    h_ap_err = _build_harness(ap_repo=_FailingApRepo())
    entry_err = h_ap_err["client"].get(
        "/portal",
        params=_hpe_query(),
        headers={"Accept": "application/json"},
    )
    assert entry_err.status_code == 503
    assert entry_err.json()["error"]["code"] == "FAIL_CLOSED"
    assert "simulated database outage" not in entry_err.text.lower()

    # 3. DB error on /portal/decision returns 503 and creates zero sessions
    failing_repo = _FailingDeliveryRepo(fail_on_consume=True)
    h_dec_err = _build_harness(delivery_repo=failing_repo)
    client_dec: TestClient = h_dec_err["client"]
    entry_ok = client_dec.get("/portal", params=_hpe_query())
    assert entry_ok.status_code == 200
    hidden_ok = _extract_hidden_inputs(entry_ok.text)

    dec_err = client_dec.post(
        "/portal/decision",
        json={
            "attempt_id": hidden_ok["attempt_id"],
            "attempt_token": hidden_ok["attempt_token"],
            "csrf_token": hidden_ok["csrf_token"],
            "decision": "ACCEPT",
        },
        headers={"Accept": "application/json"},
    )
    assert dec_err.status_code == 503
    assert dec_err.json()["error"]["code"] == "FAIL_CLOSED"
    assert "simulated database outage" not in dec_err.text.lower()
    assert len(failing_repo.list_sessions()) == 0

    # 4. Adapter integration/unreachable error returns 503 with zero active sessions
    failing_adapter = _FailingGrantAdapter(
        adapter_error,
        mac_hash_salt=_TEST_MAC_PEPPER,
        mac_hash_key_version="v1",
    )
    h_adp_err = _build_harness(adapter_override=failing_adapter)
    client_adp: TestClient = h_adp_err["client"]
    entry_adp = client_adp.get("/portal", params=_hpe_query())
    assert entry_adp.status_code == 200
    hidden_adp = _extract_hidden_inputs(entry_adp.text)

    adp_res = client_adp.post(
        "/portal/decision",
        json={
            "attempt_id": hidden_adp["attempt_id"],
            "attempt_token": hidden_adp["attempt_token"],
            "csrf_token": hidden_adp["csrf_token"],
            "decision": "ACCEPT",
        },
        headers={"Accept": "application/json"},
    )
    assert adp_res.status_code == 503
    assert len(h_adp_err["delivery_repo"].list_sessions()) == 0


def test_inv1_control_data_separation_via_internal_aaa() -> None:
    h = _build_harness()
    client: TestClient = h["client"]

    # Missing/invalid internal token fails closed (401/403)
    assert client.post("/internal/aaa/accounting", json={}).status_code == 401
    assert (
        client.post(
            "/internal/aaa/accounting",
            json={},
            headers={"X-Internal-AAA-Token": "wrong-token"},
        ).status_code
        == 403
    )

    entry = client.get("/portal", params=_hpe_query())
    assert entry.status_code == 200
    hidden = _extract_hidden_inputs(entry.text)
    attempt_id = uuid.UUID(hidden["attempt_id"])
    attempt_token = hidden["attempt_token"]

    accept = client.post(
        "/portal/decision",
        json={
            "attempt_id": hidden["attempt_id"],
            "attempt_token": attempt_token,
            "csrf_token": hidden["csrf_token"],
            "decision": "ACCEPT",
        },
        headers={"Accept": "application/json"},
    )
    assert accept.status_code == 200
    session_id = uuid.UUID(accept.json()["session_id"])
    _seed_aaa_session_from_accept(h, attempt_id=attempt_id, session_id=session_id)

    now: datetime = h["clock"]()
    # ACCESS_ACCEPT must NOT activate session (INV-1)
    auth_res = client.post(
        "/internal/aaa/auth-decision",
        json={
            "attempt_id": str(attempt_id),
            "decision": "ACCESS_ACCEPT",
            "occurred_at": now.isoformat(),
        },
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert auth_res.status_code == 200
    assert auth_res.json()["lifecycle_state"] == SessionLifecycleState.PENDING.value

    # Accounting Start activates session
    start_res = client.post(
        "/internal/aaa/accounting",
        json={
            "Acct-Status-Type": "Start",
            "Acct-Session-Id": "acct-cp1-16-001",
            "User-Name": str(attempt_id),
            "Event-Timestamp": int(now.timestamp()),
        },
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert start_res.status_code == 200
    assert start_res.json()["session_lifecycle_state"] == SessionLifecycleState.ACTIVE.value
    assert start_res.json()["session_observation_state"] == SessionObservationState.FRESH.value

    # Mirror session transition in delivery repo so status endpoint reflects authoritative state
    updated = h["aaa_repo"].get_session(SEED_TENANT_ID, session_id)
    assert updated is not None
    delivery_session = next(
        s for s in h["delivery_repo"].list_sessions() if s.session_id == session_id
    )
    h["delivery_repo"].update_session_for_test(
        attempt_id,
        delivery_session.model_copy(
            update={
                "lifecycle_state": updated.lifecycle_state,
                "observation_state": updated.observation_state,
                "started_at": updated.started_at,
                "last_observed_at": updated.last_observed_at,
            }
        ),
    )
    active_status = client.get(
        f"/portal/status/{attempt_id}",
        headers={"X-Attempt-Token": attempt_token},
    )
    assert active_status.status_code == 200
    assert active_status.json()["connected"] is True

    # Accounting Stop ends session
    stop_ts = now + timedelta(seconds=30)
    stop_res = client.post(
        "/internal/aaa/accounting",
        json={
            "Acct-Status-Type": "Stop",
            "Acct-Session-Id": "acct-cp1-16-001",
            "User-Name": str(attempt_id),
            "Event-Timestamp": int(stop_ts.timestamp()),
        },
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert stop_res.status_code == 200
    assert stop_res.json()["session_lifecycle_state"] == SessionLifecycleState.ENDED.value

    ended = h["aaa_repo"].get_session(SEED_TENANT_ID, session_id)
    assert ended is not None
    delivery_session_end = next(
        s for s in h["delivery_repo"].list_sessions() if s.session_id == session_id
    )
    h["delivery_repo"].update_session_for_test(
        attempt_id,
        delivery_session_end.model_copy(
            update={
                "lifecycle_state": ended.lifecycle_state,
                "ended_at": ended.ended_at,
                "last_observed_at": ended.last_observed_at,
            }
        ),
    )
    ended_status = client.get(
        f"/portal/status/{attempt_id}",
        headers={"X-Attempt-Token": attempt_token},
    )
    assert ended_status.status_code == 200
    assert ended_status.json()["connected"] is False


# ---------------------------------------------------------------------------
# Live PostgreSQL 16 integration tests (gated on SWM_TEST_DATABASE_URL)
# ---------------------------------------------------------------------------

_LIVE_URL = os.environ.get("SWM_TEST_DATABASE_URL", "").strip()

live_pg = pytest.mark.skipif(
    not _LIVE_URL,
    reason=(
        "SWM_TEST_DATABASE_URL not set: live PostgreSQL 16 end-to-end portal tests skipped. "
        "Point it at a dedicated empty *test* database."
    ),
)


def _alembic_config() -> Config:
    return Config(str(BACKEND_DIR / "alembic.ini"))


@live_pg
def test_live_pg16_portal_flow_fail_closed_and_inv1() -> None:
    url = normalize_async_database_url(_LIVE_URL)
    database = url.rsplit("/", 1)[-1].split("?", 1)[0]
    if "test" not in database.lower():
        pytest.fail(
            f"Refusing destructive live test on database {database!r}: name must contain 'test'."
        )

    async def _scenario() -> None:
        engine = create_async_engine_from_url(url, use_null_pool=True)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
                await conn.execute(text("CREATE SCHEMA public"))
                cfg = _alembic_config()

                def _upgrade(sync_conn: Any) -> None:
                    cfg.attributes["connection"] = sync_conn
                    command.upgrade(cfg, "head")

                await conn.run_sync(_upgrade)
                test_ap_mac_hash = hash_mac(_SYNTHETIC_AP_MAC, _TEST_MAC_PEPPER, key_version="v1")
                await conn.execute(
                    text("UPDATE access_points SET ap_mac_hash = :mac_hash WHERE ap_id = :ap_id"),
                    {"mac_hash": test_ap_mac_hash, "ap_id": SEED_AP22_ID},
                )
        finally:
            await engine.dispose()

        settings = Settings(
            env=AppEnv.DEV,
            database_url=SecretStr(url),
            app_secret_key=SecretStr(_TEST_APP_SECRET),
            csrf_secret_key=SecretStr(_TEST_CSRF_SECRET),
            mac_hash_pepper=SecretStr(_TEST_MAC_PEPPER),
            pii_encryption_key=SecretStr(base64.urlsafe_b64encode(b"D" * 32).decode("ascii")),
            allow_mock_adapter=False,
        )
        app = create_app(
            settings,
            internal_aaa_token=_TEST_AAA_TOKEN,
            manage_db_lifecycle=True,
        )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="https://portal.test.example",
            ) as client:
                # 1. /readyz -> 200
                ready = await client.get("/readyz")
                assert ready.status_code == 200
                assert ready.json() == {"status": "ready"}

                # 2. TC-CP1-04: DECLINE
                entry_dec = await client.get("/portal", params=_hpe_query())
                assert entry_dec.status_code == 200
                hidden_dec = _extract_hidden_inputs(entry_dec.text)
                dec_res = await client.post(
                    "/portal/decision",
                    json={
                        "attempt_id": hidden_dec["attempt_id"],
                        "attempt_token": hidden_dec["attempt_token"],
                        "csrf_token": hidden_dec["csrf_token"],
                        "decision": "DECLINE",
                    },
                    headers={"Accept": "application/json"},
                )
                assert dec_res.status_code == 200
                assert dec_res.json()["status"] == "DECLINED"

                # 3. TC-CP1-05: EXPIRED via DB clock update
                entry_exp = await client.get("/portal", params=_hpe_query())
                assert entry_exp.status_code == 200
                hidden_exp = _extract_hidden_inputs(entry_exp.text)
                db_engine = app.state.runtime.engine
                async with db_engine.begin() as conn:
                    await conn.execute(
                        text(
                            "UPDATE portal_attempts "
                            "SET created_at = now() - interval '10 minutes', "
                            "expires_at = now() - interval '1 minute' "
                            "WHERE attempt_id = :a"
                        ),
                        {"a": uuid.UUID(hidden_exp["attempt_id"])},
                    )
                exp_res = await client.post(
                    "/portal/decision",
                    json={
                        "attempt_id": hidden_exp["attempt_id"],
                        "attempt_token": hidden_exp["attempt_token"],
                        "csrf_token": hidden_exp["csrf_token"],
                        "decision": "ACCEPT",
                    },
                    headers={"Accept": "application/json"},
                )
                assert exp_res.status_code == 403
                assert exp_res.json()["error"]["code"] == "TOKEN_EXPIRED"

                # 4. Open Redirect blocked -> 403
                redir_res = await client.get(
                    "/portal",
                    params=_hpe_query(post="evil.example.net"),
                    headers={"Accept": "application/json"},
                )
                assert redir_res.status_code == 403
                assert redir_res.json()["error"]["code"] == "FORBIDDEN"

                # 5. TC-CP1-06: ACCEPT + replay atomic rowcount=0 + INV-1 Start/Stop
                entry_ok = await client.get("/portal", params=_hpe_query())
                assert entry_ok.status_code == 200
                hidden_ok = _extract_hidden_inputs(entry_ok.text)
                attempt_id_str = hidden_ok["attempt_id"]
                attempt_token = hidden_ok["attempt_token"]

                accept_res = await client.post(
                    "/portal/decision",
                    json={
                        "attempt_id": attempt_id_str,
                        "attempt_token": attempt_token,
                        "csrf_token": hidden_ok["csrf_token"],
                        "decision": "ACCEPT",
                    },
                    headers={"Accept": "application/json"},
                )
                assert accept_res.status_code == 200
                assert accept_res.json()["session_lifecycle_state"] == "PENDING"

                replay_res = await client.post(
                    "/portal/decision",
                    json={
                        "attempt_id": attempt_id_str,
                        "attempt_token": attempt_token,
                        "csrf_token": hidden_ok["csrf_token"],
                        "decision": "ACCEPT",
                    },
                    headers={"Accept": "application/json"},
                )
                assert replay_res.status_code == 403
                assert replay_res.json()["error"]["code"] == "TOKEN_EXPIRED"

                async with db_engine.connect() as conn:
                    sess_count = await conn.scalar(
                        text("SELECT count(*) FROM network_sessions WHERE attempt_id = :a"),
                        {"a": uuid.UUID(attempt_id_str)},
                    )
                    assert sess_count == 1
                    assert SEED_AP_MAC_HASH.startswith("v1:")

                pending_status = await client.get(
                    f"/portal/status/{attempt_id_str}",
                    headers={"X-Attempt-Token": attempt_token},
                )
                assert pending_status.status_code == 200
                assert pending_status.json()["connected"] is False

                now_utc = datetime.now(UTC)
                start_res = await client.post(
                    "/internal/aaa/accounting",
                    json={
                        "Acct-Status-Type": "Start",
                        "Acct-Session-Id": "acct-live-pg16-001",
                        "User-Name": attempt_id_str,
                        "Event-Timestamp": int(now_utc.timestamp()),
                    },
                    headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
                )
                assert start_res.status_code == 200
                assert start_res.json()["session_lifecycle_state"] == "ACTIVE"

                active_status = await client.get(
                    f"/portal/status/{attempt_id_str}",
                    headers={"X-Attempt-Token": attempt_token},
                )
                assert active_status.status_code == 200
                assert active_status.json()["connected"] is True

                stop_res = await client.post(
                    "/internal/aaa/accounting",
                    json={
                        "Acct-Status-Type": "Stop",
                        "Acct-Session-Id": "acct-live-pg16-001",
                        "User-Name": attempt_id_str,
                        "Event-Timestamp": int((now_utc + timedelta(seconds=15)).timestamp()),
                    },
                    headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
                )
                assert stop_res.status_code == 200
                assert stop_res.json()["session_lifecycle_state"] == "ENDED"

                ended_status = await client.get(
                    f"/portal/status/{attempt_id_str}",
                    headers={"X-Attempt-Token": attempt_token},
                )
                assert ended_status.status_code == 200
                assert ended_status.json()["connected"] is False

    asyncio.run(_scenario())
