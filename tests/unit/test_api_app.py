"""Unit and HTTP API tests for CP1-13 FastAPI app, middleware, Fail-Closed, and INV-1..5."""

from __future__ import annotations

import base64
import re
import uuid
from collections import deque
from collections.abc import AsyncGenerator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from swm.adapters.hpe_instant_on import DEFAULT_ALLOWED_GRANT_HOSTS, HpeInstantOnAdapter
from swm.adapters.registry import AdapterRegistry, build_default_registry
from swm.api.deps import (
    AppRuntime,
    get_db_session,
    resolve_internal_aaa_token,
    resolve_portal_rate_limit,
)
from swm.api.middleware import PortalRateLimitMiddleware
from swm.config import AppEnv, Settings
from swm.core.crypto import hash_mac
from swm.core.errors import FailClosedError
from swm.db.enums import (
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
from swm.db.models import NetworkSession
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
from swm.main import create_app
from swm.modules.aaa import (
    AccountingIngest,
    InMemoryAaaRepository,
    NetworkSessionRecord,
    SessionConcurrencyError,
    SessionReconciliationRecord,
)
from swm.modules.analytics import EventIngest, InMemoryAnalyticsEventRepository
from swm.modules.cms import CampaignCandidateRecord, CampaignResolver
from swm.modules.delivery import (
    InMemoryDeliveryRepository,
    PortalService,
)
from swm.modules.nms import (
    AccessPointRecord,
    ApBindingBundle,
    ApRegistry,
    LocationRecord,
    TenantRecord,
)

_TEST_APP_SECRET = "test-app-secret-key-at-least-32-bytes-long"
_TEST_CSRF_SECRET = "test-csrf-secret-key-at-least-32-bytes-long"
_TEST_MAC_PEPPER = "test-mac-hash-pepper-at-least-32-bytes-long"
_TEST_AAA_TOKEN = "test-internal-aaa-token-at-least-32-bytes-long"
_SYNTHETIC_CLIENT_MAC = "02:11:22:33:44:55"
_SYNTHETIC_AP_MAC = "02:AA:BB:CC:DD:EE"
_SYNTHETIC_CLIENT_IP = "198.51.100.42"
_SYNTHETIC_PROXY_IP = "203.0.113.10"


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
            b
            for b in self._bundles
            if b.access_point.vendor_code.lower() == vendor_code.lower()
            and b.access_point.ap_identifier == ap_identifier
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


def _build_test_harness(
    *,
    db_ready: bool = True,
    rate_limit_per_min: int = 30,
) -> dict[str, Any]:
    clock = _MutableClock(datetime.now(UTC).replace(microsecond=0))
    settings = _make_dev_settings()
    registry = AdapterRegistry.from_settings(settings)
    registry.register(HpeInstantOnAdapter.from_settings(settings))

    ap_mac_hash = hash_mac(_SYNTHETIC_AP_MAC, _TEST_MAC_PEPPER, key_version="v1")
    ap_bundle = ApBindingBundle(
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
    campaign = CampaignCandidateRecord(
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

    delivery_repo = InMemoryDeliveryRepository()
    analytics_repo = InMemoryAnalyticsEventRepository()
    event_ingest = EventIngest(analytics_repo, clock=clock)
    aaa_repo = InMemoryAaaRepository()
    aaa_ingest = AccountingIngest(aaa_repo, event_ingest, clock=clock)

    portal_service = PortalService.from_settings(
        settings,
        repository=delivery_repo,
        adapter_registry=registry,
        ap_registry=ApRegistry(_InMemoryApRepo([ap_bundle])),
        campaign_resolver=CampaignResolver(_InMemoryCampaignRepo([campaign])),
        event_ingest=event_ingest,
        clock=clock,
    )

    async def _db_health() -> bool:
        return db_ready

    async def _lookup_attempt(attempt_id: uuid.UUID) -> Any:
        return await delivery_repo.get_attempt(attempt_id)

    async def _resolve_tenant(_payload: Any) -> uuid.UUID:
        return SEED_TENANT_ID

    app = create_app(
        settings,
        adapter_registry=registry,
        internal_aaa_token=_TEST_AAA_TOKEN,
        portal_rate_limit_per_min=rate_limit_per_min,
        manage_db_lifecycle=False,
        db_health_check=_db_health,
        portal_service_provider=lambda: portal_service,
        aaa_ingest_provider=lambda: aaa_ingest,
        event_ingest_provider=lambda: event_ingest,
        attempt_lookup_provider=_lookup_attempt,
        aaa_tenant_resolver=_resolve_tenant,
    )

    return {
        "app": app,
        "client": TestClient(app, raise_server_exceptions=False),
        "clock": clock,
        "delivery_repo": delivery_repo,
        "analytics_repo": analytics_repo,
        "aaa_repo": aaa_repo,
        "event_ingest": event_ingest,
    }


def _extract_hidden_inputs(html: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for match in re.finditer(
        r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"',
        html,
    ):
        fields[match.group(1)] = match.group(2)
    return fields


def test_app_boots_and_openapi_exposes_all_cp1_routes() -> None:
    app = create_app(_make_dev_settings(), manage_db_lifecycle=False)
    paths = set(app.openapi()["paths"].keys())
    assert {
        "/healthz",
        "/readyz",
        "/portal",
        "/portal/decision",
        "/portal/event",
        "/portal/status/{attempt_id}",
        "/internal/aaa/accounting",
        "/internal/aaa/auth-decision",
    }.issubset(paths)


def test_healthz_and_readyz_endpoints() -> None:
    h_ok = _build_test_harness(db_ready=True)
    res_h = h_ok["client"].get("/healthz")
    assert res_h.status_code == 200
    assert res_h.json() == {"status": "ok"}

    res_r = h_ok["client"].get("/readyz")
    assert res_r.status_code == 200
    assert res_r.json() == {"status": "ready"}

    h_down = _build_test_harness(db_ready=False)
    res_down = h_down["client"].get("/readyz")
    assert res_down.status_code == 503
    body = res_down.json()
    assert body["error"]["code"] == "FAIL_CLOSED"
    assert body["error"]["correlation_id"]


def test_portal_entry_renders_flow_config_and_dynamic_csp() -> None:
    h = _build_test_harness()
    client: TestClient = h["client"]

    # Bare /portal fails closed with 400 VALIDATION
    bad_json = client.get("/portal", headers={"Accept": "application/json"})
    assert bad_json.status_code == 400
    assert bad_json.json()["error"]["code"] == "VALIDATION"

    bad_html = client.get("/portal", headers={"Accept": "text/html"})
    assert bad_html.status_code == 400
    assert "Fail-Closed" in bad_html.text

    # Valid AP22 entry renders DB portal_flow_config text & documents
    ok = client.get("/portal", params=_hpe_query())
    assert ok.status_code == 200
    assert "Chao mung ban den voi CTIN Lab WiFi (demo)." in ok.text
    assert "Dieu khoan su dung WiFi (noi dung gia lap cho Lab)." in ok.text
    csp = ok.headers["Content-Security-Policy"]
    assert "form-action 'self';" in csp
    assert "captive-2022.aio.cloudauth.net" not in csp


def test_portal_decision_accept_decline_replay_and_status_auth() -> None:
    h = _build_test_harness()
    client: TestClient = h["client"]

    entry_res = client.get("/portal", params=_hpe_query())
    assert entry_res.status_code == 200
    hidden = _extract_hidden_inputs(entry_res.text)
    attempt_id = uuid.UUID(hidden["attempt_id"])
    attempt_token = hidden["attempt_token"]
    csrf_token = hidden["csrf_token"]

    # GET /portal/status without header (even with query param) MUST return 401
    assert client.get(f"/portal/status/{attempt_id}").status_code == 401
    assert (
        client.get(
            f"/portal/status/{attempt_id}",
            params={"attempt_token": attempt_token},
        ).status_code
        == 401
    )
    assert (
        client.get(
            f"/portal/status/{attempt_id}",
            headers={"X-Attempt-Token": "wrong-token"},
        ).status_code
        == 404
    )

    # ACCEPT returns dynamic CSP allowing validated AP22 grant host
    accept_res = client.post(
        "/portal/decision",
        data={
            "attempt_id": str(attempt_id),
            "attempt_token": attempt_token,
            "csrf_token": csrf_token,
            "decision": "ACCEPT",
        },
        headers={"Accept": "text/html"},
    )
    assert accept_res.status_code == 200
    assert (
        "form-action 'self' https://captive-2022.aio.cloudauth.net"
        in (accept_res.headers["Content-Security-Policy"])
    )
    assert "swm-grant-form" in accept_res.text

    # INV-1: PENDING session -> connected=False
    status_pending = client.get(
        f"/portal/status/{attempt_id}",
        headers={"X-Attempt-Token": attempt_token},
    )
    assert status_pending.status_code == 200
    assert status_pending.json()["connected"] is False
    assert status_pending.json()["session_lifecycle_state"] == "PENDING"

    # Replay attempt token -> 403 TOKEN_EXPIRED
    replay_res = client.post(
        "/portal/decision",
        json={
            "attempt_id": str(attempt_id),
            "attempt_token": attempt_token,
            "csrf_token": csrf_token,
            "decision": "ACCEPT",
        },
        headers={"Accept": "application/json"},
    )
    assert replay_res.status_code == 403
    assert replay_res.json()["error"]["code"] == "TOKEN_EXPIRED"

    # DECLINE path creates no session
    entry2 = client.get("/portal", params=_hpe_query())
    hidden2 = _extract_hidden_inputs(entry2.text)
    decline_res = client.post(
        "/portal/decision",
        json={
            "attempt_id": hidden2["attempt_id"],
            "attempt_token": hidden2["attempt_token"],
            "csrf_token": hidden2["csrf_token"],
            "decision": "DECLINE",
        },
        headers={"Accept": "application/json"},
    )
    assert decline_res.status_code == 200
    assert decline_res.json()["status"] == "DECLINED"
    assert (
        client.get(
            f"/portal/status/{hidden2['attempt_id']}",
            headers={"X-Attempt-Token": hidden2["attempt_token"]},
        ).json()["session_id"]
        is None
    )


def test_portal_event_validates_state_ttl_and_naive_datetime() -> None:
    h = _build_test_harness()
    client: TestClient = h["client"]

    entry = client.get("/portal", params=_hpe_query())
    hidden = _extract_hidden_inputs(entry.text)
    attempt_id = hidden["attempt_id"]
    attempt_token = hidden["attempt_token"]

    # Naive occurred_at -> 400 VALIDATION (not 503)
    naive_res = client.post(
        "/portal/event",
        json={
            "attempt_id": attempt_id,
            "attempt_token": attempt_token,
            "event_id": "evt-naive-1",
            "event_type": "IMPRESSION",
            "occurred_at": "2026-12-17T10:00:00",
        },
    )
    assert naive_res.status_code == 400
    assert naive_res.json()["error"]["code"] == "VALIDATION"

    # Valid event -> 202 and deduplicated on replay
    ok1 = client.post(
        "/portal/event",
        json={
            "attempt_id": attempt_id,
            "attempt_token": attempt_token,
            "event_id": "evt-ok-1",
            "event_type": "IMPRESSION",
        },
    )
    assert ok1.status_code == 202
    assert ok1.json()["deduplicated"] is False

    ok2 = client.post(
        "/portal/event",
        json={
            "attempt_id": attempt_id,
            "attempt_token": attempt_token,
            "event_id": "evt-ok-1",
            "event_type": "IMPRESSION",
        },
    )
    assert ok2.status_code == 202
    assert ok2.json()["deduplicated"] is True

    # Declined attempt rejects further client events with 403 TOKEN_EXPIRED
    client.post(
        "/portal/decision",
        json={
            "attempt_id": attempt_id,
            "attempt_token": attempt_token,
            "csrf_token": hidden["csrf_token"],
            "decision": "DECLINE",
        },
        headers={"Accept": "application/json"},
    )
    after_decline = client.post(
        "/portal/event",
        json={
            "attempt_id": attempt_id,
            "attempt_token": attempt_token,
            "event_id": "evt-after-decline",
            "event_type": "CLICK",
        },
    )
    assert after_decline.status_code == 403
    assert after_decline.json()["error"]["code"] == "TOKEN_EXPIRED"

    # Expired attempt rejects client events with 403 TOKEN_EXPIRED
    entry2 = client.get("/portal", params=_hpe_query())
    hidden2 = _extract_hidden_inputs(entry2.text)
    att_id2 = uuid.UUID(hidden2["attempt_id"])
    attempt_rec = h["delivery_repo"]._attempts[att_id2]
    expired_past = datetime.now(UTC) - timedelta(seconds=10)
    h["delivery_repo"]._attempts[att_id2] = attempt_rec.model_copy(
        update={
            "created_at": expired_past - timedelta(seconds=300),
            "expires_at": expired_past,
            "status": PortalAttemptStatus.RENDERED,
        }
    )
    expired_res = client.post(
        "/portal/event",
        json={
            "attempt_id": hidden2["attempt_id"],
            "attempt_token": hidden2["attempt_token"],
            "event_id": "evt-expired",
            "event_type": "CLICK",
        },
    )
    assert expired_res.status_code == 403
    assert expired_res.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_internal_aaa_auth_accounting_and_naive_datetime() -> None:
    h = _build_test_harness()
    client: TestClient = h["client"]

    # Seed pending session into both delivery & aaa repos via portal ACCEPT
    entry = client.get("/portal", params=_hpe_query())
    hidden = _extract_hidden_inputs(entry.text)
    att_id = uuid.UUID(hidden["attempt_id"])
    accept = client.post(
        "/portal/decision",
        json={
            "attempt_id": hidden["attempt_id"],
            "attempt_token": hidden["attempt_token"],
            "csrf_token": hidden["csrf_token"],
            "decision": "ACCEPT",
        },
        headers={"Accept": "application/json"},
    )
    assert accept.status_code == 200
    sess_id = uuid.UUID(accept.json()["session_id"])
    now = h["clock"]()
    h["aaa_repo"].add_session(
        SessionReconciliationRecord(
            session=NetworkSessionRecord(
                session_id=sess_id,
                tenant_id=SEED_TENANT_ID,
                attempt_id=att_id,
                ap_id=SEED_AP22_ID,
                lifecycle_state=SessionLifecycleState.PENDING,
                observation_state=SessionObservationState.UNKNOWN,
                created_at=now,
                updated_at=now,
            ),
            location_id=SEED_LOCATION_ID,
            campaign_revision_id=SEED_DEFAULT_REVISION_ID,
            correlation_id="corr-aaa-1",
        )
    )

    # Auth enforcement
    assert client.post("/internal/aaa/accounting", json={}).status_code == 401
    assert (
        client.post(
            "/internal/aaa/accounting",
            json={},
            headers={"X-Internal-AAA-Token": "wrong"},
        ).status_code
        == 403
    )

    # Naive occurred_at on auth-decision -> 400 VALIDATION
    naive_auth = client.post(
        "/internal/aaa/auth-decision",
        json={
            "attempt_id": str(att_id),
            "decision": "ACCESS_ACCEPT",
            "occurred_at": "2026-12-17T10:00:00",
        },
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert naive_auth.status_code == 400
    assert naive_auth.json()["error"]["code"] == "VALIDATION"

    # ACCESS_ACCEPT keeps PENDING (INV-1)
    auth_ok = client.post(
        "/internal/aaa/auth-decision",
        json={
            "attempt_id": str(att_id),
            "decision": "ACCESS_ACCEPT",
            "occurred_at": now.isoformat(),
        },
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert auth_ok.status_code == 200
    assert auth_ok.json()["lifecycle_state"] == "PENDING"

    # Accounting START transitions PENDING -> ACTIVE
    acct_ok = client.post(
        "/internal/aaa/accounting",
        json={
            "Acct-Status-Type": "Start",
            "Acct-Session-Id": "acct-api-001",
            "User-Name": str(att_id),
            "Event-Timestamp": int(now.timestamp()),
        },
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert acct_ok.status_code == 200
    assert acct_ok.json()["session_lifecycle_state"] == "ACTIVE"
    assert acct_ok.json()["session_observation_state"] == "FRESH"


def test_rate_limit_uses_x_real_ip_and_rejects_non_positive() -> None:
    h = _build_test_harness(rate_limit_per_min=2)
    client: TestClient = h["client"]

    for i in range(2):
        res = client.get(
            "/portal",
            headers={
                "X-Real-IP": _SYNTHETIC_PROXY_IP,
                "X-Forwarded-For": f"198.51.100.{100 + i}, {_SYNTHETIC_PROXY_IP}",
            },
        )
        assert res.status_code == 400

    blocked = client.get(
        "/portal",
        headers={
            "X-Real-IP": _SYNTHETIC_PROXY_IP,
            "X-Forwarded-For": f"198.51.100.250, {_SYNTHETIC_PROXY_IP}",
        },
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMIT"

    with pytest.raises(ValueError, match="positive"):
        PortalRateLimitMiddleware(h["app"], limit_per_min=0)
    with pytest.raises(ValueError, match="positive"):
        resolve_portal_rate_limit(explicit_limit=0)


def test_rate_limit_evicts_buckets_bounded_memory() -> None:
    now = 100.0
    mw = PortalRateLimitMiddleware(
        create_app(_make_dev_settings(), manage_db_lifecycle=False),
        limit_per_min=5,
        window_seconds=60.0,
        max_buckets=3,
        clock=lambda: now,
    )
    mw._buckets["expired-ip"] = deque([10.0])
    mw._buckets["ip-1"] = deque([80.0])
    mw._buckets["ip-2"] = deque([85.0])
    mw._buckets["ip-3"] = deque([90.0])
    mw._buckets["ip-4"] = deque([95.0])

    mw._prune_buckets(now - 60.0)
    assert "expired-ip" not in mw._buckets
    assert len(mw._buckets) <= 3
    assert "ip-4" in mw._buckets


@pytest.mark.asyncio
async def test_get_db_session_rolls_back_on_rollback_required_swm_error() -> None:
    mock_session = AsyncMock()
    mock_session.new = ()

    class _FakeCtx:
        async def __aenter__(self) -> Any:
            return mock_session

        async def __aexit__(self, *args: Any) -> bool:
            return False

    runtime = AppRuntime(
        settings=_make_dev_settings(),
        adapter_registry=build_default_registry(_make_dev_settings()),
        templates=create_app(
            _make_dev_settings(), manage_db_lifecycle=False
        ).state.runtime.templates,
        internal_aaa_token=_TEST_AAA_TOKEN,
        session_factory=_FakeCtx,  # type: ignore[arg-type]
    )

    gen = get_db_session(runtime)
    assert isinstance(gen, AsyncGenerator)
    yielded = await anext(gen)
    assert yielded is mock_session
    with pytest.raises(FailClosedError):
        await gen.athrow(FailClosedError("grant event failed", rollback_required=True))
    mock_session.rollback.assert_awaited_once()
    mock_session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_db_session_rolls_back_when_new_network_session_pending() -> None:
    mock_session = AsyncMock()
    mock_session.new = [NetworkSession()]

    class _FakeCtx:
        async def __aenter__(self) -> Any:
            return mock_session

        async def __aexit__(self, *args: Any) -> bool:
            return False

    settings = _make_dev_settings()
    runtime = AppRuntime(
        settings=settings,
        adapter_registry=build_default_registry(settings),
        templates=create_app(settings, manage_db_lifecycle=False).state.runtime.templates,
        internal_aaa_token=_TEST_AAA_TOKEN,
        session_factory=_FakeCtx,  # type: ignore[arg-type]
    )

    gen = get_db_session(runtime)
    assert isinstance(gen, AsyncGenerator)
    await anext(gen)
    with pytest.raises(FailClosedError):
        await gen.athrow(FailClosedError("late failure"))
    mock_session.rollback.assert_awaited_once()
    mock_session.commit.assert_not_awaited()


def test_non_dev_internal_aaa_token_min_length_32() -> None:
    non_dev = Settings(
        env=AppEnv.LAB,
        database_url=SecretStr(
            "postgresql+asyncpg://swm:strong-lab-db-pass-9876543210@db:5432/swm"
        ),
        app_secret_key=SecretStr("lab-app-secret-key-at-least-32-chars-long-01"),
        mac_hash_pepper=SecretStr("lab-mac-pepper-key-at-least-32-chars-long-02"),
        pii_encryption_key=SecretStr(base64.urlsafe_b64encode(b"C" * 32).decode("ascii")),
        allow_mock_adapter=False,
    )
    with pytest.raises(ValueError, match="at least 32"):
        resolve_internal_aaa_token(non_dev, explicit_token="short-20-char-token!")
    token = resolve_internal_aaa_token(
        non_dev, explicit_token="valid-non-dev-aaa-token-with-36-chars"
    )
    assert len(token) >= 32

    app = create_app(non_dev, internal_aaa_token=token, manage_db_lifecycle=False)
    assert isinstance(app.state.runtime, AppRuntime)


def test_internal_aaa_negative_replay_conflict_and_unresolved_tenant() -> None:
    h = _build_test_harness()
    client: TestClient = h["client"]
    app = h["app"]
    now = h["clock"]()

    # /internal/aaa/auth-decision auth enforcement
    body_auth = {
        "attempt_id": str(uuid.uuid4()),
        "decision": "ACCESS_REJECT",
        "occurred_at": now.isoformat(),
    }
    assert client.post("/internal/aaa/auth-decision", json=body_auth).status_code == 401
    assert (
        client.post(
            "/internal/aaa/auth-decision",
            json=body_auth,
            headers={"X-Internal-AAA-Token": "   "},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/internal/aaa/auth-decision",
            json=body_auth,
            headers={"X-Internal-AAA-Token": "wrong-token"},
        ).status_code
        == 403
    )
    # Unknown attempt -> 404
    assert (
        client.post(
            "/internal/aaa/auth-decision",
            json=body_auth,
            headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
        ).status_code
        == 404
    )
    # extra="forbid" rejects client-supplied tenant_id -> 400
    spoof_auth = client.post(
        "/internal/aaa/auth-decision",
        json={**body_auth, "tenant_id": str(SEED_TENANT_ID)},
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert spoof_auth.status_code == 400
    assert spoof_auth.json()["error"]["code"] == "VALIDATION"

    # ACCESS_REJECT moves PENDING -> FAILED
    entry = client.get("/portal", params=_hpe_query())
    hidden = _extract_hidden_inputs(entry.text)
    att_id = uuid.UUID(hidden["attempt_id"])
    accept = client.post(
        "/portal/decision",
        json={
            "attempt_id": hidden["attempt_id"],
            "attempt_token": hidden["attempt_token"],
            "csrf_token": hidden["csrf_token"],
            "decision": "ACCEPT",
        },
        headers={"Accept": "application/json"},
    )
    assert accept.status_code == 200
    # JSON response must NOT widen CSP form-action to grant host
    assert "captive-2022.aio.cloudauth.net" not in accept.headers["content-security-policy"]

    sess_id = uuid.UUID(accept.json()["session_id"])
    h["aaa_repo"].add_session(
        SessionReconciliationRecord(
            session=NetworkSessionRecord(
                session_id=sess_id,
                tenant_id=SEED_TENANT_ID,
                attempt_id=att_id,
                ap_id=SEED_AP22_ID,
                lifecycle_state=SessionLifecycleState.PENDING,
                observation_state=SessionObservationState.UNKNOWN,
                created_at=now,
                updated_at=now,
            ),
            location_id=SEED_LOCATION_ID,
            campaign_revision_id=SEED_DEFAULT_REVISION_ID,
            correlation_id="corr-aaa-reject",
        )
    )
    rej = client.post(
        "/internal/aaa/auth-decision",
        json={
            "attempt_id": str(att_id),
            "decision": "ACCESS_REJECT",
            "occurred_at": now.isoformat(),
            "reason": "pap_failed",
        },
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert rej.status_code == 200
    assert rej.json()["lifecycle_state"] == "FAILED"

    # /internal/aaa/accounting invalid payload -> 400
    bad_acct = client.post(
        "/internal/aaa/accounting",
        json={"Acct-Status-Type": "BogusType"},
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert bad_acct.status_code == 400
    assert bad_acct.json()["error"]["code"] == "VALIDATION"

    # Accounting duplicate replay -> deduplicated=True, session_updated=False
    acct_payload = {
        "Acct-Status-Type": "Start",
        "Acct-Session-Id": "acct-replay-001",
        "User-Name": str(att_id),
        "Event-Timestamp": int(now.timestamp()),
    }
    first = client.post(
        "/internal/aaa/accounting",
        json=acct_payload,
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert first.status_code == 200
    replay = client.post(
        "/internal/aaa/accounting",
        json=acct_payload,
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert replay.status_code == 200
    assert replay.json()["deduplicated"] is True
    assert replay.json()["session_updated"] is False

    # Unresolved tenant -> 404
    async def _no_tenant(_payload: Any) -> Any:
        return None

    app.state.runtime.aaa_tenant_resolver = _no_tenant
    missing_tenant = client.post(
        "/internal/aaa/accounting",
        json=acct_payload,
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert missing_tenant.status_code == 404
    assert missing_tenant.json()["error"]["code"] == "NOT_FOUND"

    # SessionConcurrencyError -> 409 CONFLICT
    async def _restore_tenant(_payload: Any) -> Any:
        return SEED_TENANT_ID

    class _ConflictIngest:
        async def handle(self, _event: Any) -> Any:
            raise SessionConcurrencyError("row version mismatch")

    app.state.runtime.aaa_tenant_resolver = _restore_tenant
    app.state.runtime.aaa_ingest_provider = _ConflictIngest
    conflict = client.post(
        "/internal/aaa/accounting",
        json=acct_payload,
        headers={"X-Internal-AAA-Token": _TEST_AAA_TOKEN},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "CONFLICT"


def test_portal_decision_csrf_malformed_and_event_abuse_contracts() -> None:
    h = _build_test_harness()
    client: TestClient = h["client"]

    entry1 = client.get("/portal", params=_hpe_query())
    hidden1 = _extract_hidden_inputs(entry1.text)
    entry2 = client.get("/portal", params=_hpe_query())
    hidden2 = _extract_hidden_inputs(entry2.text)

    # Missing CSRF -> 400 VALIDATION; invalid/cross-attempt CSRF -> 403 FORBIDDEN
    for bad_csrf, expected_status in (
        ("", 400),
        ("invalid.sig", 403),
        (hidden2["csrf_token"], 403),
    ):
        res = client.post(
            "/portal/decision",
            json={
                "attempt_id": hidden1["attempt_id"],
                "attempt_token": hidden1["attempt_token"],
                "csrf_token": bad_csrf,
                "decision": "ACCEPT",
            },
            headers={"Accept": "application/json"},
        )
        assert res.status_code == expected_status

    # Malformed JSON and non-object JSON -> 400
    bad_json = client.post(
        "/portal/decision",
        content="{not-json",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    assert bad_json.status_code == 400
    arr_json = client.post(
        "/portal/decision",
        json=["not", "an", "object"],
        headers={"Accept": "application/json"},
    )
    assert arr_json.status_code == 400

    # /portal/event negative contracts
    bad_evt_type = client.post(
        "/portal/event",
        json={
            "attempt_id": hidden1["attempt_id"],
            "attempt_token": hidden1["attempt_token"],
            "event_id": "evt-bad-type",
            "event_type": "SESSION_ACTIVE",
        },
    )
    assert bad_evt_type.status_code == 400
    extra_tenant = client.post(
        "/portal/event",
        json={
            "attempt_id": hidden1["attempt_id"],
            "attempt_token": hidden1["attempt_token"],
            "event_id": "evt-spoof-tenant",
            "event_type": "CLICK",
            "tenant_id": str(SEED_TENANT_ID),
        },
    )
    assert extra_tenant.status_code == 400
    wrong_tok = client.post(
        "/portal/event",
        json={
            "attempt_id": hidden1["attempt_id"],
            "attempt_token": "wrong-attempt-token",
            "event_id": "evt-wrong-tok",
            "event_type": "CLICK",
        },
    )
    assert wrong_tok.status_code == 403

    # Deeply nested JSON (> 32) is quarantined (202 QUARANTINED) without RecursionError
    nested: dict[str, Any] = {"leaf": "ok"}
    for _ in range(40):
        nested = {"n": nested}
    deep_res = client.post(
        "/portal/event",
        json={
            "attempt_id": hidden1["attempt_id"],
            "attempt_token": f" {hidden1['attempt_token']} ",
            "event_id": "evt-deep-json",
            "event_type": "CLICK",
            "payload": nested,
        },
    )
    assert deep_res.status_code == 202
    assert deep_res.json()["status"] == "QUARANTINED"

    # PII payload quarantined
    pii_res = client.post(
        "/portal/event",
        json={
            "attempt_id": hidden1["attempt_id"],
            "attempt_token": hidden1["attempt_token"],
            "event_id": "evt-pii",
            "event_type": "CLICK",
            "payload": {"note": "0901234567"},
        },
    )
    assert pii_res.status_code == 202
    assert pii_res.json()["status"] == "QUARANTINED"


def test_portal_status_anti_enumeration_lazy_expiry_and_readyz_failures() -> None:
    h = _build_test_harness()
    client: TestClient = h["client"]

    entry = client.get("/portal", params=_hpe_query())
    hidden = _extract_hidden_inputs(entry.text)

    # Anti-enumeration: unknown UUID and wrong token return identical error code/status/message
    unknown = client.get(
        f"/portal/status/{uuid.uuid4()}",
        headers={"X-Attempt-Token": "some-token"},
    )
    wrong = client.get(
        f"/portal/status/{hidden['attempt_id']}",
        headers={"X-Attempt-Token": "wrong-token"},
    )
    assert unknown.status_code == 404
    assert wrong.status_code == 404
    assert unknown.json()["error"]["code"] == wrong.json()["error"]["code"]
    assert unknown.json()["error"]["message"] == wrong.json()["error"]["message"]

    # Whitespace token -> 401; malformed UUID -> 400
    assert (
        client.get(
            f"/portal/status/{hidden['attempt_id']}",
            headers={"X-Attempt-Token": "   "},
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/portal/status/not-a-uuid",
            headers={"X-Attempt-Token": hidden["attempt_token"]},
        ).status_code
        == 400
    )

    # Lazy expiry transitions RENDERED -> EXPIRED
    h["clock"].advance(seconds=301)
    expired = client.get(
        f"/portal/status/{hidden['attempt_id']}",
        headers={"X-Attempt-Token": hidden["attempt_token"]},
    )
    assert expired.status_code == 200
    assert expired.json()["attempt_status"] == "EXPIRED"
    assert expired.json()["connected"] is False

    # /readyz when db_health_check raises exception -> 503 FAIL_CLOSED without detail leak
    async def _boom() -> bool:
        raise RuntimeError("secret-db-password-leak")

    h["app"].state.runtime.db_health_check = _boom
    ready_err = client.get("/readyz")
    assert ready_err.status_code == 503
    assert ready_err.json()["error"]["code"] == "FAIL_CLOSED"
    assert "secret-db-password-leak" not in ready_err.text

    # /readyz when both db_health_check and engine are None -> 503 FAIL_CLOSED
    h["app"].state.runtime.db_health_check = None
    h["app"].state.runtime.engine = None
    ready_none = client.get("/readyz")
    assert ready_none.status_code == 503
    assert ready_none.json()["error"]["code"] == "FAIL_CLOSED"
