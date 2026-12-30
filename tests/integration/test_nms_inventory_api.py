"""CP2-06 integration tests: Admin Auth/CSRF/RBAC (TC-CP2-11), NMS soft CRUD, Capability Truth,
RADIUS observation separation (TC-CP2-12), INV-5 dual-stack scans, and live PG16 verification.

* Always-run HTTP integration tests exercise the real FastAPI app, middleware, AuthService,
  NmsInventoryService, AdapterRegistry, HpeInstantOnAdapter, AccountingIngest, and EventIngest.
* Live PostgreSQL 16 tests (``@live_pg``) require ``SWM_TEST_DATABASE_URL`` pointing at a
  dedicated empty database whose name contains ``test``.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.conftest import (
    TEST_AAA_TOKEN,
    TEST_APP_SECRET,
    TEST_CSRF_SECRET,
    TEST_MAC_PEPPER,
    MutableClock,
    make_dev_settings,
)

from swm.adapters.base import CapabilityState
from swm.adapters.hpe_instant_on import HPE_INSTANT_ON_VENDOR_CODE
from swm.adapters.registry import build_default_registry
from swm.core.auth import (
    AuthService,
    InMemoryAuthRepository,
    MembershipRecord,
    RoleRecord,
    UserRecord,
)
from swm.core.auth_config import (
    ADMIN_CSRF_COOKIE_NAME,
    ADMIN_CSRF_HEADER_NAME,
    ADMIN_SESSION_COOKIE_NAME,
    AuthConfig,
)
from swm.core.auth_ratelimit import LoginRateLimiter
from swm.core.auth_security import hash_password
from swm.core.crypto import AesGcmCipher, hash_mac
from swm.core.errors import ConflictError, ValidationError
from swm.core.time import ensure_utc
from swm.db.enums import (
    AdminPermission,
    ApHealthState,
    ApStatus,
    LocationStatus,
    LocationType,
    MembershipStatus,
    PortalAttemptStatus,
    SessionLifecycleState,
    SessionObservationState,
    SourceChannel,
    SystemRoleName,
    TenantStatus,
    UserStatus,
)
from swm.db.seed import (
    SEED_AP22_CAPABILITY_PROFILE,
    SEED_AP22_ID,
    SEED_AP_IDENTIFIER,
    SEED_AP_MAC_HASH,
    SEED_DEFAULT_REVISION_ID,
    SEED_LOCATION_CODE,
    SEED_LOCATION_ID,
    SEED_SSID_MAP,
    SEED_TENANT_ID,
)
from swm.db.seed_cp2 import SEED_ROLE_NMS_OPERATOR_ID, SEED_ROLE_TENANT_ADMIN_ID
from swm.db.session import create_async_engine_from_url, create_session_factory
from swm.main import create_app
from swm.modules.aaa import (
    AccountingIngest,
    InMemoryAaaRepository,
    NetworkSessionRecord,
    SessionReconciliationRecord,
)
from swm.modules.analytics import EventIngest, InMemoryAnalyticsEventRepository
from swm.modules.delivery import PortalAttemptRecord
from swm.modules.nms import (
    DEFAULT_SESSION_STALE_SECONDS,
    AccessPointEntity,
    InMemoryNmsInventoryRepository,
    LocationEntity,
    NmsConfig,
    NmsInventoryService,
    NmsSessionRecord,
    SqlAlchemyNmsInventoryRepository,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_SWM_DIR = BACKEND_DIR / "src" / "swm"
ADMIN_UI_SRC_DIR = REPO_ROOT / "admin-ui" / "src"
BACKEND_INV5_SCRIPT = REPO_ROOT / "infra" / "scripts" / "check_zero_vendor_branching.py"
ADMIN_UI_INV5_SCRIPT = REPO_ROOT / "admin-ui" / "scripts" / "check-zero-vendor-branching.mjs"

_OTHER_TENANT_ID = uuid.UUID("00000000-0000-4000-8000-000000009999")
_OTHER_LOCATION_ID = uuid.UUID("00000000-0000-4000-8000-000000009201")
_OTHER_AP_ID = uuid.UUID("00000000-0000-4000-8000-000000009301")
_VIEWER_ROLE_ID = uuid.UUID("00000000-0000-4000-8000-000000000711")
_SCOPED_ROLE_ID = uuid.UUID("00000000-0000-4000-8000-000000000712")
_ADMIN_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000811")
_VIEWER_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000812")
_SCOPED_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000813")
_BASE_TIME = datetime(2026, 12, 30, 9, 0, 0, tzinfo=UTC)
_PASSWORD = "StrongIntegrationPass!2026"
_SYNTHETIC_CLIENT_MAC = "02:11:22:33:44:66"
_SYNTHETIC_AP_MAC = "02:AA:BB:CC:DD:11"


class _RecordingAuditWriter:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def log(self, **kwargs: Any) -> None:
        self.events.append(kwargs)


class _SyncedNmsInventoryRepository(InMemoryNmsInventoryRepository):
    """Test double reading live AAA sessions from ``InMemoryAaaRepository``."""

    def __init__(
        self,
        *,
        aaa_repo: InMemoryAaaRepository,
        tracked_sessions: dict[uuid.UUID, list[uuid.UUID]],
        locations: Sequence[LocationEntity] = (),
        access_points: Sequence[AccessPointEntity] = (),
    ) -> None:
        super().__init__(locations=locations, access_points=access_points)
        self._aaa_repo = aaa_repo
        self._tracked_sessions = tracked_sessions

    def _project_sessions(self, tenant_id: uuid.UUID, ap_id: uuid.UUID) -> list[NmsSessionRecord]:
        projected: list[NmsSessionRecord] = []
        for sess_id in self._tracked_sessions.get(ap_id, ()):
            aaa_sess = self._aaa_repo.get_session(tenant_id, sess_id)
            if aaa_sess is None or aaa_sess.ap_id != ap_id:
                continue
            projected.append(
                NmsSessionRecord(
                    session_id=aaa_sess.session_id,
                    tenant_id=aaa_sess.tenant_id,
                    attempt_id=aaa_sess.attempt_id,
                    ap_id=aaa_sess.ap_id,
                    external_session_id=aaa_sess.external_session_id,
                    lifecycle_state=aaa_sess.lifecycle_state,
                    observation_state=aaa_sess.observation_state,
                    started_at=aaa_sess.started_at,
                    ended_at=aaa_sess.ended_at,
                    last_observed_at=aaa_sess.last_observed_at,
                    end_reason=aaa_sess.end_reason,
                    bytes_in=aaa_sess.bytes_in,
                    bytes_out=aaa_sess.bytes_out,
                    created_at=aaa_sess.created_at,
                    updated_at=aaa_sess.updated_at,
                    row_version=aaa_sess.row_version,
                )
            )
        return projected

    def _apply_live_observed(self, ap: AccessPointEntity) -> AccessPointEntity:
        latest = ap.last_observed_at
        for sess in self._project_sessions(ap.tenant_id, ap.ap_id):
            if sess.last_observed_at is None:
                continue
            cand = ensure_utc(sess.last_observed_at)
            if latest is None or cand > ensure_utc(latest):
                latest = cand
        return ap.model_copy(update={"last_observed_at": latest})

    async def get_access_point(
        self, tenant_id: uuid.UUID, ap_id: uuid.UUID
    ) -> AccessPointEntity | None:
        ap = await super().get_access_point(tenant_id, ap_id)
        return self._apply_live_observed(ap) if ap is not None else None

    async def list_access_points(self, tenant_id: uuid.UUID) -> Sequence[AccessPointEntity]:
        rows = await super().list_access_points(tenant_id)
        return [self._apply_live_observed(row) for row in rows]

    async def list_ap_sessions(
        self, tenant_id: uuid.UUID, ap_id: uuid.UUID
    ) -> Sequence[NmsSessionRecord]:
        items = self._project_sessions(tenant_id, ap_id)
        return sorted(
            items,
            key=lambda s: (
                ensure_utc(s.last_observed_at or s.started_at or s.created_at),
                ensure_utc(s.created_at),
            ),
            reverse=True,
        )


def _seed_location(
    *,
    location_id: uuid.UUID,
    tenant_id: uuid.UUID = SEED_TENANT_ID,
    parent_id: uuid.UUID | None = None,
    location_code: str,
    name: str,
    location_type: LocationType,
    status: LocationStatus = LocationStatus.ACTIVE,
) -> LocationEntity:
    return LocationEntity(
        location_id=location_id,
        tenant_id=tenant_id,
        parent_id=parent_id,
        location_code=location_code,
        name=name,
        type=location_type,
        status=status,
        timezone="Asia/Ho_Chi_Minh" if parent_id is None else None,
        created_at=_BASE_TIME,
        updated_at=_BASE_TIME,
        row_version=1,
    )


def _seed_ap(
    *,
    ap_id: uuid.UUID = SEED_AP22_ID,
    tenant_id: uuid.UUID = SEED_TENANT_ID,
    location_id: uuid.UUID = SEED_LOCATION_ID,
    vendor_code: str = HPE_INSTANT_ON_VENDOR_CODE,
    ap_identifier: str = SEED_AP_IDENTIFIER,
    ap_mac_hash: str | None = SEED_AP_MAC_HASH,
    capability_profile: dict[str, Any] | None = None,
    health_state: ApHealthState = ApHealthState.UNKNOWN,
    status: ApStatus = ApStatus.ACTIVE,
) -> AccessPointEntity:
    return AccessPointEntity(
        ap_id=ap_id,
        tenant_id=tenant_id,
        location_id=location_id,
        vendor_code=vendor_code,
        model_code="AP22-RW",
        ap_identifier=ap_identifier,
        ap_mac_hash=ap_mac_hash,
        ssid_map=dict(SEED_SSID_MAP),
        capability_profile_json=dict(
            SEED_AP22_CAPABILITY_PROFILE if capability_profile is None else capability_profile
        ),
        allowed_grant_hosts_json=("captive-2022.aio.cloudauth.net",),
        adapter_version="0.1.0",
        health_state=health_state,
        last_observed_at=None,
        status=status,
        created_at=_BASE_TIME,
        updated_at=_BASE_TIME,
        row_version=1,
    )


def _build_integration_harness(
    *,
    scoped_location_ids: list[uuid.UUID] | None = None,
    extra_locations: list[LocationEntity] | None = None,
    extra_aps: list[AccessPointEntity] | None = None,
    primary_ap_override: AccessPointEntity | None = None,
    stale_seconds: int = DEFAULT_SESSION_STALE_SECONDS,
) -> dict[str, Any]:
    clock = MutableClock(_BASE_TIME)
    settings = make_dev_settings(allow_mock_adapter=False)
    registry = build_default_registry(settings)
    pii_cipher = AesGcmCipher.from_base64_key(
        settings.pii_encryption_key.get_secret_value(),
        version=settings.pii_encryption_key_version,
    )
    pw_hash = hash_password(_PASSWORD, memory_cost=8192, iterations=1, lanes=1)

    auth_repo = InMemoryAuthRepository(
        users=[
            UserRecord(
                user_id=_ADMIN_USER_ID,
                email="admin@example.com",
                display_name="Integration Admin",
                password_hash=pw_hash,
                status=UserStatus.ACTIVE,
                auth_version=1,
            ),
            UserRecord(
                user_id=_VIEWER_USER_ID,
                email="viewer@example.com",
                display_name="NMS Viewer",
                password_hash=pw_hash,
                status=UserStatus.ACTIVE,
                auth_version=1,
            ),
            UserRecord(
                user_id=_SCOPED_USER_ID,
                email="scoped@example.com",
                display_name="Scoped Operator",
                password_hash=pw_hash,
                status=UserStatus.ACTIVE,
                auth_version=1,
            ),
        ],
        roles=[
            RoleRecord(
                role_id=SEED_ROLE_TENANT_ADMIN_ID,
                tenant_id=None,
                name=SystemRoleName.TENANT_ADMIN.value,
                permissions=(
                    AdminPermission.NMS_VIEW.value,
                    AdminPermission.NMS_MANAGE.value,
                    AdminPermission.CAMPAIGN_MANAGE.value,
                    AdminPermission.AUDIT_VIEW.value,
                ),
            ),
            RoleRecord(
                role_id=SEED_ROLE_NMS_OPERATOR_ID,
                tenant_id=None,
                name=SystemRoleName.NMS_OPERATOR.value,
                permissions=(
                    AdminPermission.NMS_VIEW.value,
                    AdminPermission.NMS_MANAGE.value,
                ),
            ),
            RoleRecord(
                role_id=_VIEWER_ROLE_ID,
                tenant_id=None,
                name="nms_viewer",
                permissions=(AdminPermission.NMS_VIEW.value,),
            ),
            RoleRecord(
                role_id=_SCOPED_ROLE_ID,
                tenant_id=None,
                name="scoped_operator",
                permissions=(
                    AdminPermission.NMS_VIEW.value,
                    AdminPermission.NMS_MANAGE.value,
                ),
            ),
        ],
        memberships=[
            MembershipRecord(
                membership_id=uuid.uuid4(),
                tenant_id=SEED_TENANT_ID,
                user_id=_ADMIN_USER_ID,
                role_ids=(SEED_ROLE_TENANT_ADMIN_ID,),
                location_scope={"all": True, "location_ids": []},
                status=MembershipStatus.ACTIVE,
                auth_version=1,
            ),
            MembershipRecord(
                membership_id=uuid.uuid4(),
                tenant_id=SEED_TENANT_ID,
                user_id=_VIEWER_USER_ID,
                role_ids=(_VIEWER_ROLE_ID,),
                location_scope={"all": True, "location_ids": []},
                status=MembershipStatus.ACTIVE,
                auth_version=1,
            ),
            MembershipRecord(
                membership_id=uuid.uuid4(),
                tenant_id=SEED_TENANT_ID,
                user_id=_SCOPED_USER_ID,
                role_ids=(_SCOPED_ROLE_ID,),
                location_scope={
                    "all": False,
                    "location_ids": [str(lid) for lid in (scoped_location_ids or [])],
                },
                status=MembershipStatus.ACTIVE,
                auth_version=1,
            ),
        ],
        tenant_statuses={
            SEED_TENANT_ID: TenantStatus.ACTIVE,
            _OTHER_TENANT_ID: TenantStatus.ACTIVE,
        },
    )

    locations = [
        _seed_location(
            location_id=SEED_LOCATION_ID,
            location_code=SEED_LOCATION_CODE,
            name="CTIN Lab Site 01",
            location_type=LocationType.SITE,
        ),
        _seed_location(
            location_id=_OTHER_LOCATION_ID,
            tenant_id=_OTHER_TENANT_ID,
            location_code="other-site-01",
            name="Other Tenant Site",
            location_type=LocationType.SITE,
        ),
    ]
    if extra_locations:
        locations.extend(extra_locations)

    ap_mac_hash = hash_mac(_SYNTHETIC_AP_MAC, TEST_MAC_PEPPER, key_version="v1")
    primary_ap = primary_ap_override or _seed_ap(ap_mac_hash=ap_mac_hash)
    aps = [
        primary_ap,
        _seed_ap(
            ap_id=_OTHER_AP_ID,
            tenant_id=_OTHER_TENANT_ID,
            location_id=_OTHER_LOCATION_ID,
            ap_identifier="other-ap-01",
        ),
    ]
    if extra_aps:
        aps.extend(extra_aps)

    aaa_repo = InMemoryAaaRepository()
    analytics_repo = InMemoryAnalyticsEventRepository()
    event_ingest = EventIngest(analytics_repo, clock=clock)
    aaa_ingest = AccountingIngest(aaa_repo, event_ingest, clock=clock)
    tracked_sessions: dict[uuid.UUID, list[uuid.UUID]] = {}
    attempts_by_id: dict[uuid.UUID, PortalAttemptRecord] = {}

    nms_repo = _SyncedNmsInventoryRepository(
        aaa_repo=aaa_repo,
        tracked_sessions=tracked_sessions,
        locations=locations,
        access_points=aps,
    )
    audit = _RecordingAuditWriter()
    auth_config = AuthConfig(
        session_ttl_seconds=3600,
        mfa_enabled=False,
        cookie_secure=True,
        login_rate_limit_per_min=50,
        login_ip_rate_limit_per_min=100,
        login_rate_limit_window_seconds=60.0,
    )
    auth_service = AuthService(
        auth_repo,
        app_signing_key=TEST_APP_SECRET,
        csrf_signing_key=TEST_CSRF_SECRET,
        auth_config=auth_config,
        rate_limiter=LoginRateLimiter(account_limit=50, ip_limit=100, window_seconds=60.0),
        pii_cipher=pii_cipher,
        audit_writer=audit,
        clock=clock,
    )
    nms_service = NmsInventoryService(
        nms_repo,
        registry,
        mac_hash_pepper=TEST_MAC_PEPPER,
        mac_hash_key_version="v1",
        nms_config=NmsConfig(session_stale_seconds=stale_seconds),
        audit_writer=audit,
        clock=clock,
    )

    async def _lookup_attempt(attempt_id: uuid.UUID) -> PortalAttemptRecord | None:
        return attempts_by_id.get(attempt_id)

    async def _resolve_aaa_tenant(_payload: Any) -> uuid.UUID | None:
        return SEED_TENANT_ID

    app = create_app(
        settings,
        adapter_registry=registry,
        internal_aaa_token=TEST_AAA_TOKEN,
        manage_db_lifecycle=False,
        aaa_ingest_provider=lambda: aaa_ingest,
        event_ingest_provider=lambda: event_ingest,
        attempt_lookup_provider=_lookup_attempt,
        aaa_tenant_resolver=_resolve_aaa_tenant,
    )
    app.state.auth_config = auth_config
    app.state.auth_service_provider = lambda: auth_service
    app.state.nms_inventory_service_provider = lambda: nms_service

    client = TestClient(app, base_url="https://admin.example.com", raise_server_exceptions=False)
    return {
        "client": client,
        "clock": clock,
        "aaa_repo": aaa_repo,
        "analytics_repo": analytics_repo,
        "nms_repo": nms_repo,
        "audit": audit,
        "tracked_sessions": tracked_sessions,
        "attempts_by_id": attempts_by_id,
        "ap_mac_hash": ap_mac_hash,
    }


def _login(client: TestClient, email: str) -> tuple[dict[str, str], dict[str, str]]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": _PASSWORD})
    assert res.status_code == 200
    raw_cookies = res.headers.get_list("set-cookie")
    cookie_map = {header.split("=", 1)[0].strip(): header for header in raw_cookies}
    csrf = client.cookies.get(ADMIN_CSRF_COOKIE_NAME)
    assert csrf is not None
    return {ADMIN_CSRF_HEADER_NAME: csrf}, cookie_map


def test_tc_cp2_11_auth_cookie_csrf_revocation_rbac_and_idor() -> None:
    bldg_a = uuid.UUID("00000000-0000-4000-8000-000000000231")
    floor_a1 = uuid.UUID("00000000-0000-4000-8000-000000000232")
    zone_a1 = uuid.UUID("00000000-0000-4000-8000-000000000233")
    bldg_b = uuid.UUID("00000000-0000-4000-8000-000000000234")
    ap_a = uuid.UUID("00000000-0000-4000-8000-000000000331")
    ap_b = uuid.UUID("00000000-0000-4000-8000-000000000332")

    h = _build_integration_harness(
        scoped_location_ids=[bldg_a],
        extra_locations=[
            _seed_location(
                location_id=bldg_a,
                parent_id=SEED_LOCATION_ID,
                location_code="bldg-a",
                name="Building A",
                location_type=LocationType.BUILDING,
            ),
            _seed_location(
                location_id=floor_a1,
                parent_id=bldg_a,
                location_code="floor-a1",
                name="Floor A1",
                location_type=LocationType.FLOOR,
            ),
            _seed_location(
                location_id=zone_a1,
                parent_id=floor_a1,
                location_code="zone-a1",
                name="Zone A1",
                location_type=LocationType.ZONE,
            ),
            _seed_location(
                location_id=bldg_b,
                parent_id=SEED_LOCATION_ID,
                location_code="bldg-b",
                name="Building B",
                location_type=LocationType.BUILDING,
            ),
        ],
        extra_aps=[
            _seed_ap(ap_id=ap_a, location_id=zone_a1, ap_identifier="ap-a-zone"),
            _seed_ap(ap_id=ap_b, location_id=bldg_b, ap_identifier="ap-b-main"),
        ],
    )
    client: TestClient = h["client"]

    # 1. Cookie posture check (HttpOnly, Secure, SameSite=Strict, host-only without Domain)
    admin_headers, cookies = _login(client, "admin@example.com")
    sess_hdr = cookies[ADMIN_SESSION_COOKIE_NAME].lower()
    csrf_hdr = cookies[ADMIN_CSRF_COOKIE_NAME].lower()
    assert "httponly" in sess_hdr
    assert "secure" in sess_hdr
    assert "samesite=strict" in sess_hdr
    assert "domain=" not in sess_hdr
    assert "httponly" not in csrf_hdr
    assert "secure" in csrf_hdr
    assert "samesite=strict" in csrf_hdr
    assert "domain=" not in csrf_hdr

    # 2. Missing / tampered CSRF token on mutating NMS endpoint -> 403 FORBIDDEN
    assert (
        client.post(
            "/api/v1/admin/locations",
            json={"location_code": "no-csrf", "name": "No CSRF", "type": "SITE"},
        ).status_code
        == 403
    )
    tampered_res = client.post(
        "/api/v1/admin/locations",
        headers={ADMIN_CSRF_HEADER_NAME: "tampered-csrf-value"},
        json={"location_code": "bad-csrf", "name": "Bad CSRF", "type": "SITE"},
    )
    assert tampered_res.status_code == 403
    assert tampered_res.json()["error"]["code"] == "FORBIDDEN"

    # 3. Client-supplied tenant_id / health_state / capability_profile_json rejected -> 400
    assert (
        client.post(
            "/api/v1/admin/locations",
            headers=admin_headers,
            json={
                "location_code": "spoof-t",
                "name": "Spoof",
                "type": "SITE",
                "tenant_id": str(_OTHER_TENANT_ID),
            },
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/v1/admin/access-points/{SEED_AP22_ID}",
            headers=admin_headers,
            json={"row_version": 1, "health_state": "HEALTHY"},
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/v1/admin/access-points/{SEED_AP22_ID}",
            headers=admin_headers,
            json={"row_version": 1, "capability_profile_json": {"tier2": {}}},
        ).status_code
        == 400
    )

    # 4. Cross-tenant IDOR always returns 404 (never leaks existence)
    assert client.get(f"/api/v1/admin/locations/{_OTHER_LOCATION_ID}").status_code == 404
    assert (
        client.patch(
            f"/api/v1/admin/locations/{_OTHER_LOCATION_ID}",
            headers=admin_headers,
            json={"row_version": 1, "name": "Hijack"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/admin/locations/{_OTHER_LOCATION_ID}/archive",
            headers=admin_headers,
            json={"row_version": 1},
        ).status_code
        == 404
    )
    assert client.get(f"/api/v1/admin/access-points/{_OTHER_AP_ID}").status_code == 404
    assert client.get(f"/api/v1/admin/access-points/{_OTHER_AP_ID}/capabilities").status_code == 404
    assert client.get(f"/api/v1/admin/access-points/{_OTHER_AP_ID}/sessions").status_code == 404
    assert (
        client.patch(
            f"/api/v1/admin/access-points/{_OTHER_AP_ID}",
            headers=admin_headers,
            json={"row_version": 1, "status": "MAINTENANCE"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/admin/access-points/{_OTHER_AP_ID}/retire",
            headers=admin_headers,
            json={"row_version": 1},
        ).status_code
        == 404
    )

    # 5. Logout revokes session server-side; replaying old session cookie returns 401
    old_session_cookie = client.cookies.get(ADMIN_SESSION_COOKIE_NAME)
    assert old_session_cookie is not None
    assert client.post("/api/v1/auth/logout", headers=admin_headers).status_code == 204
    client.cookies.set(ADMIN_SESSION_COOKIE_NAME, old_session_cookie)
    assert client.get("/api/v1/admin/locations").status_code == 401
    assert client.get("/api/v1/admin/access-points").status_code == 401
    client.cookies.clear()

    # 6. Viewer (nms.view only) reads OK, denied 403 on all mutations
    viewer_headers, _ = _login(client, "viewer@example.com")
    assert client.get("/api/v1/admin/vendors").status_code == 200
    assert client.get("/api/v1/admin/locations").status_code == 200
    assert client.get("/api/v1/admin/access-points").status_code == 200
    assert (
        client.post(
            "/api/v1/admin/locations",
            headers=viewer_headers,
            json={"location_code": "deny-loc", "name": "Deny", "type": "SITE"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/admin/locations/{bldg_a}",
            headers=viewer_headers,
            json={"row_version": 1, "name": "Deny"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/admin/locations/{bldg_a}/archive",
            headers=viewer_headers,
            json={"row_version": 1},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/admin/access-points/{ap_a}/retire",
            headers=viewer_headers,
            json={"row_version": 1},
        ).status_code
        == 403
    )
    client.cookies.clear()

    # 7. Scoped operator accesses bldg_a subtree, blocked 403 on bldg_b & root operations
    scoped_headers, _ = _login(client, "scoped@example.com")
    scoped_locs = {i["location_id"] for i in client.get("/api/v1/admin/locations").json()["items"]}
    assert scoped_locs == {str(bldg_a), str(floor_a1), str(zone_a1)}
    scoped_aps = [ap["ap_id"] for ap in client.get("/api/v1/admin/access-points").json()]
    assert scoped_aps == [str(ap_a)]
    assert client.get(f"/api/v1/admin/locations/{zone_a1}").status_code == 200
    assert client.get(f"/api/v1/admin/locations/{bldg_b}").status_code == 403
    assert client.get(f"/api/v1/admin/access-points/{ap_b}").status_code == 403
    assert (
        client.post(
            "/api/v1/admin/locations",
            headers=scoped_headers,
            json={"location_code": "root-deny", "name": "Root Deny", "type": "SITE"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/admin/locations/{bldg_a}",
            headers=scoped_headers,
            json={"row_version": 1, "parent_id": None},
        ).status_code
        == 403
    )


def test_tc_cp2_12_location_and_ap_soft_crud_optimistic_lock_and_no_hard_delete() -> None:
    h = _build_integration_harness()
    client: TestClient = h["client"]
    headers, _ = _login(client, "admin@example.com")

    # SITE -> BUILDING -> FLOOR -> ZONE
    bldg = client.post(
        "/api/v1/admin/locations",
        headers=headers,
        json={
            "parent_id": str(SEED_LOCATION_ID),
            "location_code": "bldg-int",
            "name": "Building Int",
            "type": "BUILDING",
            "snapshot_ref": "swm-db-cp2-20261230-0900Z-01",
        },
    )
    assert bldg.status_code == 201
    bldg_id = bldg.json()["location_id"]

    floor_1 = client.post(
        "/api/v1/admin/locations",
        headers=headers,
        json={
            "parent_id": bldg_id,
            "location_code": "floor-int-1",
            "name": "Floor 1",
            "type": "FLOOR",
        },
    ).json()
    floor_2 = client.post(
        "/api/v1/admin/locations",
        headers=headers,
        json={
            "parent_id": bldg_id,
            "location_code": "floor-int-2",
            "name": "Floor 2",
            "type": "FLOOR",
        },
    ).json()
    zone = client.post(
        "/api/v1/admin/locations",
        headers=headers,
        json={
            "parent_id": floor_1["location_id"],
            "location_code": "zone-int-1",
            "name": "Zone 1",
            "type": "ZONE",
        },
    ).json()

    # Reparent zone to floor_2 (v1 -> v2) and reject stale v1 -> 409 CONFLICT
    move_ok = client.patch(
        f"/api/v1/admin/locations/{zone['location_id']}",
        headers=headers,
        json={"row_version": 1, "parent_id": floor_2["location_id"]},
    )
    assert move_ok.status_code == 200
    assert move_ok.json()["row_version"] == 2
    assert move_ok.json()["parent_id"] == floor_2["location_id"]

    stale_loc = client.patch(
        f"/api/v1/admin/locations/{zone['location_id']}",
        headers=headers,
        json={"row_version": 1, "name": "Stale"},
    )
    assert stale_loc.status_code == 409
    assert stale_loc.json()["error"]["code"] == "CONFLICT"
    assert stale_loc.json()["error"]["correlation_id"]

    # Register AP under zone (verifies mock excluded, allowlist & MAC hashing)
    vendors = [v["vendor_code"] for v in client.get("/api/v1/admin/vendors").json()]
    assert HPE_INSTANT_ON_VENDOR_CODE in vendors
    assert "mock" not in vendors

    raw_mac = "02:DE:AD:BE:EF:01"
    ap_res = client.post(
        "/api/v1/admin/access-points",
        headers=headers,
        json={
            "location_id": zone["location_id"],
            "vendor_code": HPE_INSTANT_ON_VENDOR_CODE,
            "model_code": "AP22-RW",
            "ap_identifier": "int-ap22-01",
            "ap_mac": raw_mac,
            "ssid_map": {"#CTIN-Lab-DemoBasic": "basic"},
            "allowed_grant_hosts_json": ["captive-2022.aio.cloudauth.net"],
            "snapshot_ref": "swm-ap22-cp2-20261230-0905Z-01",
        },
    )
    assert ap_res.status_code == 201
    assert raw_mac not in ap_res.text
    ap = ap_res.json()

    # Cannot archive zone while AP is still ACTIVE -> 409 CONFLICT
    assert (
        client.post(
            f"/api/v1/admin/locations/{zone['location_id']}/archive",
            headers=headers,
            json={"row_version": 2},
        ).status_code
        == 409
    )

    # Update AP (v1 -> v2) and reject stale v1 -> 409 CONFLICT
    ap_upd = client.patch(
        f"/api/v1/admin/access-points/{ap['ap_id']}",
        headers=headers,
        json={"row_version": 1, "status": "MAINTENANCE"},
    )
    assert ap_upd.status_code == 200
    assert ap_upd.json()["row_version"] == 2
    assert (
        client.patch(
            f"/api/v1/admin/access-points/{ap['ap_id']}",
            headers=headers,
            json={"row_version": 1, "status": "ACTIVE"},
        ).status_code
        == 409
    )

    # Retire AP -> zone can now be soft-archived; hard DELETE -> 405
    ap_ret = client.post(
        f"/api/v1/admin/access-points/{ap['ap_id']}/retire",
        headers=headers,
        json={"row_version": 2, "reason": "End of lab run"},
    )
    assert ap_ret.status_code == 200
    assert ap_ret.json()["status"] == "RETIRED"
    assert (
        client.delete(
            f"/api/v1/admin/access-points/{ap['ap_id']}",
            headers=headers,
        ).status_code
        == 405
    )

    zone_arch = client.post(
        f"/api/v1/admin/locations/{zone['location_id']}/archive",
        headers=headers,
        json={"row_version": 2, "reason": "Closed zone"},
    )
    assert zone_arch.status_code == 200
    assert zone_arch.json()["status"] == "ARCHIVED"
    assert (
        client.delete(
            f"/api/v1/admin/locations/{zone['location_id']}",
            headers=headers,
        ).status_code
        == 405
    )

    # Audit trail records snapshot_ref and zero raw MACs
    assert any(
        e["detail"].get("snapshot_ref") == "swm-db-cp2-20261230-0900Z-01" for e in h["audit"].events
    )
    assert any(
        e["detail"].get("snapshot_ref") == "swm-ap22-cp2-20261230-0905Z-01"
        for e in h["audit"].events
    )
    assert all(raw_mac not in str(e["detail"]) for e in h["audit"].events)


def test_tc_cp2_12_ap22_capability_truth_and_escalation_resistance() -> None:
    # Attempt to tamper stored DB row claiming HEALTHY and Tier 2 provision=SUPPORTED
    tampered_profile = {
        "vendor_code": HPE_INSTANT_ON_VENDOR_CODE,
        "tier1": dict(SEED_AP22_CAPABILITY_PROFILE["tier1"]),
        "tier2": {
            "discover": "SUPPORTED",
            "provision": "SUPPORTED",
            "readback": "SUPPORTED",
            "disconnect_session": "SUPPORTED",
            "apply_policy": "SUPPORTED",
            "fetch_telemetry": "SUPPORTED",
        },
        "grant_methods": ["HTML_FORM_POST", "RADIUS_AUTH"],
    }
    tampered_ap = _seed_ap(
        capability_profile=tampered_profile,
        health_state=ApHealthState.HEALTHY,
    )
    h = _build_integration_harness(primary_ap_override=tampered_ap)
    client: TestClient = h["client"]
    _login(client, "admin@example.com")

    ap_res = client.get(f"/api/v1/admin/access-points/{SEED_AP22_ID}")
    assert ap_res.status_code == 200
    ap_data = ap_res.json()
    assert ap_data["health_state"] == "UNKNOWN"
    assert ap_data["telemetry_capability_state"] == "UNKNOWN"

    caps = client.get(f"/api/v1/admin/access-points/{SEED_AP22_ID}/capabilities").json()
    assert all(v == CapabilityState.SUPPORTED.value for v in caps["tier1"].values())
    for op in ("discover", "provision", "readback", "disconnect_session", "apply_policy"):
        assert caps["tier2"][op] == CapabilityState.UNSUPPORTED.value
    assert caps["tier2"]["fetch_telemetry"] == CapabilityState.UNKNOWN.value
    assert all(enabled is False for enabled in caps["tier2_actions_enabled"].values())
    assert caps["manual_runbook_required"] is True
    assert caps["runbook_ref"] == "Planning/07-snapshot-rollback-and-recovery-strategy.md#3.1"


def test_tc_cp2_12_radius_observation_stale_threshold_and_inv1_separation() -> None:
    h = _build_integration_harness(stale_seconds=960)
    client: TestClient = h["client"]
    clock: MutableClock = h["clock"]
    aaa_repo: InMemoryAaaRepository = h["aaa_repo"]
    tracked_sessions: dict[uuid.UUID, list[uuid.UUID]] = h["tracked_sessions"]
    attempts_by_id: dict[uuid.UUID, PortalAttemptRecord] = h["attempts_by_id"]

    attempt_id = uuid.uuid4()
    session_id = uuid.uuid4()
    client_mac_hash = hash_mac(_SYNTHETIC_CLIENT_MAC, TEST_MAC_PEPPER, key_version="v1")
    attempt = PortalAttemptRecord(
        attempt_id=attempt_id,
        tenant_id=SEED_TENANT_ID,
        ap_id=SEED_AP22_ID,
        campaign_revision_id=SEED_DEFAULT_REVISION_ID,
        token_hash="a" * 64,
        status=PortalAttemptStatus.GRANT_INITIATED,
        client_mac_hash=client_mac_hash,
        entry_vendor_context_redacted={"network": "#CTIN-Lab-DemoBasic"},
        expires_at=_BASE_TIME + timedelta(seconds=300),
        correlation_id="corr-radius-001",
        source_channel=SourceChannel.WIFI,
        created_at=_BASE_TIME,
        consented_at=_BASE_TIME,
        grant_initiated_at=_BASE_TIME,
    )
    attempts_by_id[attempt_id] = attempt
    aaa_repo.add_session(
        SessionReconciliationRecord(
            session=NetworkSessionRecord(
                session_id=session_id,
                tenant_id=SEED_TENANT_ID,
                attempt_id=attempt_id,
                ap_id=SEED_AP22_ID,
                external_session_id=None,
                lifecycle_state=SessionLifecycleState.PENDING,
                observation_state=SessionObservationState.UNKNOWN,
                started_at=None,
                ended_at=None,
                last_observed_at=None,
                created_at=_BASE_TIME,
                updated_at=_BASE_TIME,
            ),
            location_id=SEED_LOCATION_ID,
            campaign_revision_id=SEED_DEFAULT_REVISION_ID,
            source_channel=SourceChannel.WIFI,
            correlation_id="corr-radius-001",
            correlation_key="corr-radius-001",
            client_mac_hash=client_mac_hash,
            ap_mac_hash=h["ap_mac_hash"],
        )
    )
    tracked_sessions[SEED_AP22_ID] = [session_id]

    aaa_headers = {"X-Internal-AAA-Token": TEST_AAA_TOKEN}
    _login(client, "admin@example.com")

    # 1. Access-Accept alone keeps lifecycle_state=PENDING & observation_state=UNKNOWN (INV-1)
    accept_res = client.post(
        "/internal/aaa/auth-decision",
        headers=aaa_headers,
        json={
            "attempt_id": str(attempt_id),
            "decision": "ACCESS_ACCEPT",
            "occurred_at": clock.now.isoformat(),
        },
    )
    assert accept_res.status_code == 200
    s1 = client.get(f"/api/v1/admin/access-points/{SEED_AP22_ID}/sessions").json()
    assert s1["ap_observation"]["health_state"] == "UNKNOWN"
    assert s1["ap_observation"]["last_observed_at"] is None
    assert s1["items"][0]["lifecycle_state"] == "PENDING"
    assert s1["items"][0]["observation_state"] == "UNKNOWN"

    # 2. Accounting START -> ACTIVE + FRESH; AP health_state remains UNKNOWN
    start_ts = clock.advance(seconds=5)
    start_res = client.post(
        "/internal/aaa/accounting",
        headers=aaa_headers,
        json={
            "Acct-Status-Type": "Start",
            "Acct-Session-Id": "acct-cp2-06-001",
            "User-Name": str(attempt_id),
            "Calling-Station-Id": _SYNTHETIC_CLIENT_MAC,
            "Called-Station-Id": f"{_SYNTHETIC_AP_MAC}:#CTIN-Lab-DemoBasic",
            "Event-Timestamp": int(start_ts.timestamp()),
        },
    )
    assert start_res.status_code == 200
    s2 = client.get(f"/api/v1/admin/access-points/{SEED_AP22_ID}/sessions").json()
    assert s2["ap_observation"]["health_state"] == "UNKNOWN"
    assert s2["ap_observation"]["last_observed_at"] is not None
    assert s2["items"][0]["lifecycle_state"] == "ACTIVE"
    assert s2["items"][0]["observation_state"] == "FRESH"
    assert s2["items"][0]["observation_age_seconds"] == 0

    # 3. At +900s and +960s -> still ACTIVE + FRESH
    clock.advance(seconds=900)
    s_900 = client.get(f"/api/v1/admin/access-points/{SEED_AP22_ID}/sessions").json()
    assert s_900["items"][0]["lifecycle_state"] == "ACTIVE"
    assert s_900["items"][0]["observation_state"] == "FRESH"
    assert s_900["items"][0]["observation_age_seconds"] == 900

    clock.advance(seconds=60)
    s_960 = client.get(f"/api/v1/admin/access-points/{SEED_AP22_ID}/sessions").json()
    assert s_960["items"][0]["lifecycle_state"] == "ACTIVE"
    assert s_960["items"][0]["observation_state"] == "FRESH"
    assert s_960["items"][0]["observation_age_seconds"] == 960

    # 4. At +961s (> 960s) -> ACTIVE + STALE (never inferred ENDED!)
    clock.advance(seconds=1)
    s_961 = client.get(
        f"/api/v1/admin/access-points/{SEED_AP22_ID}/sessions",
        params={"lifecycle_state": "ACTIVE", "observation_state": "STALE"},
    ).json()
    assert s_961["total"] == 1
    assert s_961["items"][0]["lifecycle_state"] == "ACTIVE"
    assert s_961["items"][0]["observation_state"] == "STALE"
    assert s_961["items"][0]["observation_age_seconds"] == 961

    # 5. Interim-Update restores FRESH and advances ap_observation.last_observed_at
    interim_ts = clock.now
    interim_res = client.post(
        "/internal/aaa/accounting",
        headers=aaa_headers,
        json={
            "Acct-Status-Type": "Interim-Update",
            "Acct-Session-Id": "acct-cp2-06-001",
            "User-Name": str(attempt_id),
            "Calling-Station-Id": _SYNTHETIC_CLIENT_MAC,
            "Called-Station-Id": f"{_SYNTHETIC_AP_MAC}:#CTIN-Lab-DemoBasic",
            "Acct-Input-Octets": 1024,
            "Acct-Output-Octets": 4096,
            "Event-Timestamp": int(interim_ts.timestamp()),
        },
    )
    assert interim_res.status_code == 200
    s_interim = client.get(f"/api/v1/admin/access-points/{SEED_AP22_ID}/sessions").json()
    assert s_interim["items"][0]["lifecycle_state"] == "ACTIVE"
    assert s_interim["items"][0]["observation_state"] == "FRESH"
    assert s_interim["items"][0]["bytes_in"] == 1024
    assert s_interim["items"][0]["bytes_out"] == 4096
    assert s_interim["ap_observation"]["health_state"] == "UNKNOWN"

    # 6. Accounting STOP transitions to ENDED + FRESH
    stop_ts = clock.advance(seconds=30)
    stop_res = client.post(
        "/internal/aaa/accounting",
        headers=aaa_headers,
        json={
            "Acct-Status-Type": "Stop",
            "Acct-Session-Id": "acct-cp2-06-001",
            "User-Name": str(attempt_id),
            "Calling-Station-Id": _SYNTHETIC_CLIENT_MAC,
            "Called-Station-Id": f"{_SYNTHETIC_AP_MAC}:#CTIN-Lab-DemoBasic",
            "Acct-Input-Octets": 2048,
            "Acct-Output-Octets": 8192,
            "Acct-Terminate-Cause": "User-Request",
            "Event-Timestamp": int(stop_ts.timestamp()),
        },
    )
    assert stop_res.status_code == 200
    s_stop = client.get(f"/api/v1/admin/access-points/{SEED_AP22_ID}/sessions").json()
    assert s_stop["items"][0]["lifecycle_state"] == "ENDED"
    assert s_stop["items"][0]["observation_state"] == "FRESH"
    assert s_stop["items"][0]["end_reason"] == "User-Request"
    assert s_stop["ap_observation"]["health_state"] == "UNKNOWN"


def test_tc_cp2_12_inv5_zero_vendor_branching_backend_and_admin_ui() -> None:
    backend_proc = subprocess.run(  # noqa: S603
        [sys.executable, str(BACKEND_INV5_SCRIPT), str(BACKEND_SWM_DIR), "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert backend_proc.returncode == 0, backend_proc.stdout + backend_proc.stderr
    backend_report = json.loads(backend_proc.stdout)
    assert backend_report["status"] == "PASS"
    assert backend_report["finding_count"] == 0

    node_bin = shutil.which("node")
    assert node_bin is not None, "node executable is required for admin-ui INV-5 check"
    ui_proc = subprocess.run(  # noqa: S603
        [node_bin, str(ADMIN_UI_INV5_SCRIPT), str(ADMIN_UI_SRC_DIR), "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ui_proc.returncode == 0, ui_proc.stdout + ui_proc.stderr
    ui_report = json.loads(ui_proc.stdout)
    assert ui_report["status"] == "PASS"
    assert ui_report["finding_count"] == 0


# ---------------------------------------------------------------------------
# Live PostgreSQL 16 integration test (skipped when SWM_TEST_DATABASE_URL unset)
# ---------------------------------------------------------------------------

_LIVE_DB_URL = os.environ.get("SWM_TEST_DATABASE_URL", "").strip()
live_pg = pytest.mark.skipif(
    not _LIVE_DB_URL,
    reason="Live PostgreSQL 16 test requires SWM_TEST_DATABASE_URL",
)


def _run_live_pg_test(coro_factory: Callable[[AsyncEngine], Awaitable[None]]) -> None:
    db_name = _LIVE_DB_URL.rsplit("/", 1)[-1].split("?", 1)[0].lower()
    if "test" not in db_name:
        pytest.fail("Refusing to run live migration test on a database name without 'test'.")

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", _LIVE_DB_URL)
    command.upgrade(cfg, "head")

    async def _runner() -> None:
        engine = create_async_engine_from_url(_LIVE_DB_URL)
        try:
            await coro_factory(engine)
        finally:
            await engine.dispose()

    asyncio.run(_runner())


@live_pg
def test_live_pg16_nms_inventory_soft_crud_and_observation() -> None:
    from swm.core.auth_rbac import AdminPrincipal, LocationScope

    async def _verify(engine: AsyncEngine) -> None:
        session_factory = create_session_factory(engine)
        settings = make_dev_settings(allow_mock_adapter=False)
        registry = build_default_registry(settings)
        principal = AdminPrincipal(
            user_id=_ADMIN_USER_ID,
            email="admin@example.com",
            display_name="PG Admin",
            tenant_id=SEED_TENANT_ID,
            membership_id=uuid.uuid4(),
            roles=(SystemRoleName.TENANT_ADMIN.value,),
            permissions=frozenset(p.value for p in AdminPermission),
            location_scope=LocationScope(all=True, location_ids=()),
            user_auth_version=1,
            membership_auth_version=1,
            session_jti="jti-live-pg",
        )
        loc_code = f"pg-bldg-{uuid.uuid4().hex[:6]}"
        ap_ident = f"pg-ap-{uuid.uuid4().hex[:6]}"

        async with session_factory() as session:
            repo = SqlAlchemyNmsInventoryRepository(session)
            service = NmsInventoryService(
                repo,
                registry,
                mac_hash_pepper=TEST_MAC_PEPPER,
                mac_hash_key_version="v1",
            )
            created_loc = await service.create_location(
                principal,
                parent_id=SEED_LOCATION_ID,
                location_code=loc_code,
                name="PG Test Building",
                location_type=LocationType.BUILDING,
            )
            with pytest.raises(ConflictError):
                await service.create_location(
                    principal,
                    parent_id=SEED_LOCATION_ID,
                    location_code=loc_code,
                    name="PG Duplicate Building",
                    location_type=LocationType.BUILDING,
                )

            updated_loc = await service.update_location(
                principal,
                created_loc.location_id,
                row_version=1,
                fields_set=frozenset({"name"}),
                name="PG Test Building v2",
            )
            assert updated_loc.row_version == 2
            with pytest.raises(ConflictError):
                await service.update_location(
                    principal,
                    created_loc.location_id,
                    row_version=1,
                    fields_set=frozenset({"name"}),
                    name="PG Stale",
                )

            created_ap = await service.create_access_point(
                principal,
                location_id=created_loc.location_id,
                vendor_code=HPE_INSTANT_ON_VENDOR_CODE,
                model_code="AP22-RW",
                ap_identifier=ap_ident,
                allowed_grant_hosts_json=["captive-2022.aio.cloudauth.net"],
            )
            assert created_ap.health_state == ApHealthState.UNKNOWN
            with pytest.raises(ValidationError):
                await service.create_access_point(
                    principal,
                    location_id=created_loc.location_id,
                    vendor_code=HPE_INSTANT_ON_VENDOR_CODE,
                    ap_identifier=f"bad-{uuid.uuid4().hex[:6]}",
                    allowed_grant_hosts_json=["http://bad.example.com"],
                )

            # Verify DB LEFT OUTER JOIN observation query executes cleanly
            page = await service.list_ap_sessions(principal, created_ap.ap_id)
            assert page.ap_observation.health_state == ApHealthState.UNKNOWN
            assert page.stale_threshold_seconds == 960
            assert await session.scalar(text("SELECT 1")) == 1
            await session.rollback()

    _run_live_pg_test(_verify)
