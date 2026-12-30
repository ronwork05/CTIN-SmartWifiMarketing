"""Unit and API contract tests for CP2-04 NMS inventory, capabilities, and observations."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from tests.conftest import (
    TEST_APP_SECRET,
    TEST_CSRF_SECRET,
    TEST_MAC_PEPPER,
    MutableClock,
    make_dev_settings,
)

from swm.adapters.base import CapabilityState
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
    AuthConfig,
)
from swm.core.auth_ratelimit import LoginRateLimiter
from swm.core.auth_security import hash_password
from swm.core.crypto import AesGcmCipher
from swm.core.errors import FailClosedError
from swm.db.enums import (
    AdminPermission,
    ApHealthState,
    ApStatus,
    LocationStatus,
    LocationType,
    MembershipStatus,
    SessionLifecycleState,
    SessionObservationState,
    SystemRoleName,
    TenantStatus,
    UserStatus,
)
from swm.db.seed import (
    SEED_AP22_CAPABILITY_PROFILE,
    SEED_AP22_ID,
    SEED_AP_IDENTIFIER,
    SEED_AP_MAC_HASH,
    SEED_AP_VENDOR_CODE,
    SEED_LOCATION_CODE,
    SEED_LOCATION_ID,
    SEED_SSID_MAP,
    SEED_TENANT_ID,
)
from swm.db.seed_cp2 import SEED_ROLE_NMS_OPERATOR_ID, SEED_ROLE_TENANT_ADMIN_ID
from swm.main import create_app
from swm.modules.nms import (
    DEFAULT_SESSION_STALE_SECONDS,
    AccessPointEntity,
    InMemoryNmsInventoryRepository,
    LocationEntity,
    NmsConfig,
    NmsInventoryService,
    NmsSessionRecord,
    SqlAlchemyNmsInventoryRepository,
    resolve_nms_config,
)

_OTHER_TENANT_ID = uuid.UUID("00000000-0000-4000-8000-000000009999")
_OTHER_LOCATION_ID = uuid.UUID("00000000-0000-4000-8000-000000009201")
_OTHER_AP_ID = uuid.UUID("00000000-0000-4000-8000-000000009301")
_VIEWER_ROLE_ID = uuid.UUID("00000000-0000-4000-8000-000000000701")
_SCOPED_ROLE_ID = uuid.UUID("00000000-0000-4000-8000-000000000702")
_VIEWER_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000802")
_SCOPED_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000803")
_ADMIN_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000801")
_BASE_TIME = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
_PASSWORD = "StrongLabAdminPass!2026"


class _RecordingAuditWriter:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def log(self, **kwargs: Any) -> None:
        self.events.append(kwargs)


def _seed_location(
    *,
    location_id: uuid.UUID,
    tenant_id: uuid.UUID = SEED_TENANT_ID,
    parent_id: uuid.UUID | None = None,
    location_code: str,
    name: str,
    location_type: LocationType,
    status: LocationStatus = LocationStatus.ACTIVE,
    row_version: int = 1,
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
        row_version=row_version,
    )


def _seed_ap(
    *,
    ap_id: uuid.UUID = SEED_AP22_ID,
    tenant_id: uuid.UUID = SEED_TENANT_ID,
    location_id: uuid.UUID = SEED_LOCATION_ID,
    vendor_code: str = SEED_AP_VENDOR_CODE,
    ap_identifier: str = SEED_AP_IDENTIFIER,
    ap_mac_hash: str | None = SEED_AP_MAC_HASH,
    health_state: ApHealthState = ApHealthState.UNKNOWN,
    last_observed_at: datetime | None = None,
    status: ApStatus = ApStatus.ACTIVE,
    row_version: int = 1,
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
        capability_profile_json=dict(SEED_AP22_CAPABILITY_PROFILE),
        allowed_grant_hosts_json=("captive-2022.aio.cloudauth.net",),
        adapter_version="0.1.0",
        health_state=health_state,
        last_observed_at=last_observed_at,
        status=status,
        created_at=_BASE_TIME,
        updated_at=_BASE_TIME,
        row_version=row_version,
    )


def _build_harness(
    *,
    allow_mock_adapter: bool = False,
    stale_seconds: int = DEFAULT_SESSION_STALE_SECONDS,
    scoped_location_ids: list[uuid.UUID] | None = None,
    extra_locations: list[LocationEntity] | None = None,
    extra_aps: list[AccessPointEntity] | None = None,
    sessions: list[NmsSessionRecord] | None = None,
) -> dict[str, Any]:
    clock = MutableClock(_BASE_TIME)
    settings = make_dev_settings(allow_mock_adapter=allow_mock_adapter)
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
                display_name="Lab Admin",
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

    aps = [
        _seed_ap(),
        _seed_ap(
            ap_id=_OTHER_AP_ID,
            tenant_id=_OTHER_TENANT_ID,
            location_id=_OTHER_LOCATION_ID,
            ap_identifier="other-ap-01",
        ),
    ]
    if extra_aps:
        aps.extend(extra_aps)

    nms_repo = InMemoryNmsInventoryRepository(
        locations=locations,
        access_points=aps,
        sessions=sessions or (),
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

    app = create_app(settings, adapter_registry=registry, manage_db_lifecycle=False)
    app.state.auth_config = auth_config
    app.state.auth_service_provider = lambda: auth_service
    app.state.nms_inventory_service_provider = lambda: nms_service

    client = TestClient(app, base_url="https://admin.example.com", raise_server_exceptions=False)
    return {
        "app": app,
        "client": client,
        "nms_repo": nms_repo,
        "nms_service": nms_service,
        "audit": audit,
        "clock": clock,
    }


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": _PASSWORD})
    assert res.status_code == 200
    csrf = client.cookies.get(ADMIN_CSRF_COOKIE_NAME)
    assert csrf is not None
    return {ADMIN_CSRF_HEADER_NAME: csrf}


def test_resolve_nms_config_defaults_and_bounds() -> None:
    assert resolve_nms_config({}).session_stale_seconds == 960
    assert resolve_nms_config({"SWM_SESSION_STALE_SECONDS": "   "}).session_stale_seconds == 960
    assert resolve_nms_config({"SWM_SESSION_STALE_SECONDS": "1200"}).session_stale_seconds == 1200
    with pytest.raises(ValueError, match="integer"):
        resolve_nms_config({"SWM_SESSION_STALE_SECONDS": "not-an-int"})
    with pytest.raises(ValueError):
        resolve_nms_config({"SWM_SESSION_STALE_SECONDS": "10"})


def test_nms_auth_csrf_rbac_and_extra_forbid() -> None:
    h = _build_harness()
    client: TestClient = h["client"]

    # Unauthenticated requests fail closed (401)
    assert client.get("/api/v1/admin/locations").status_code == 401
    assert client.get("/api/v1/admin/access-points").status_code == 401
    assert client.get("/api/v1/admin/vendors").status_code == 401
    assert client.get(f"/api/v1/admin/access-points/{SEED_AP22_ID}/sessions").status_code == 401

    # Viewer can read but cannot mutate
    viewer_headers = _login(client, "viewer@example.com")
    assert client.get("/api/v1/admin/locations").status_code == 200
    assert client.get("/api/v1/admin/access-points").status_code == 200
    assert client.get("/api/v1/admin/vendors").status_code == 200
    denied = client.post(
        "/api/v1/admin/locations",
        headers=viewer_headers,
        json={"location_code": "bldg-x", "name": "Bldg X", "type": "BUILDING"},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "FORBIDDEN"

    # Admin missing CSRF header is blocked (403)
    admin_headers = _login(client, "admin@example.com")
    no_csrf = client.post(
        "/api/v1/admin/locations",
        json={"location_code": "site-x", "name": "Site X", "type": "SITE"},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "FORBIDDEN"

    # Client-supplied tenant_id or health_state rejected by extra="forbid"
    spoof_loc = client.post(
        "/api/v1/admin/locations",
        headers=admin_headers,
        json={
            "location_code": "site-spoof",
            "name": "Spoof",
            "type": "SITE",
            "tenant_id": str(_OTHER_TENANT_ID),
        },
    )
    assert spoof_loc.status_code == 400
    assert spoof_loc.json()["error"]["code"] == "VALIDATION"

    spoof_ap = client.patch(
        f"/api/v1/admin/access-points/{SEED_AP22_ID}",
        headers=admin_headers,
        json={"row_version": 1, "health_state": "HEALTHY"},
    )
    assert spoof_ap.status_code == 400
    assert spoof_ap.json()["error"]["code"] == "VALIDATION"


def test_location_soft_crud_hierarchy_locking_and_no_hard_delete() -> None:
    h = _build_harness()
    client: TestClient = h["client"]
    headers = _login(client, "admin@example.com")

    # Build SITE -> BUILDING -> FLOOR -> ZONE
    bldg_res = client.post(
        "/api/v1/admin/locations",
        headers=headers,
        json={
            "parent_id": str(SEED_LOCATION_ID),
            "location_code": "bldg-a",
            "name": "Building A",
            "type": "BUILDING",
            "snapshot_ref": "swm-db-cp2-20261230-0800Z-01",
        },
    )
    assert bldg_res.status_code == 201
    bldg = bldg_res.json()
    assert bldg["row_version"] == 1
    assert bldg["tenant_id"] == str(SEED_TENANT_ID)

    floor_res = client.post(
        "/api/v1/admin/locations",
        headers=headers,
        json={
            "parent_id": bldg["location_id"],
            "location_code": "floor-1",
            "name": "Floor 1",
            "type": "FLOOR",
        },
    )
    assert floor_res.status_code == 201
    floor = floor_res.json()

    zone_res = client.post(
        "/api/v1/admin/locations",
        headers=headers,
        json={
            "parent_id": floor["location_id"],
            "location_code": "zone-lobby",
            "name": "Lobby Zone",
            "type": "ZONE",
        },
    )
    assert zone_res.status_code == 201
    zone = zone_res.json()

    # Duplicate location_code -> 409 CONFLICT
    dup_res = client.post(
        "/api/v1/admin/locations",
        headers=headers,
        json={
            "parent_id": str(SEED_LOCATION_ID),
            "location_code": "bldg-a",
            "name": "Duplicate Bldg",
            "type": "BUILDING",
        },
    )
    assert dup_res.status_code == 409
    assert dup_res.json()["error"]["code"] == "CONFLICT"

    # Invalid rank (SITE under BUILDING, BUILDING under FLOOR) -> 400
    assert (
        client.post(
            "/api/v1/admin/locations",
            headers=headers,
            json={
                "parent_id": bldg["location_id"],
                "location_code": "bad-site",
                "name": "Bad Site",
                "type": "SITE",
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/admin/locations",
            headers=headers,
            json={
                "parent_id": floor["location_id"],
                "location_code": "bad-bldg",
                "name": "Bad Bldg",
                "type": "BUILDING",
            },
        ).status_code
        == 400
    )

    # Invalid timezone -> 400
    assert (
        client.patch(
            f"/api/v1/admin/locations/{zone['location_id']}",
            headers=headers,
            json={"row_version": 1, "timezone": "Mars/Olympus"},
        ).status_code
        == 400
    )

    # Self-parent and cycle rejected -> 400
    assert (
        client.patch(
            f"/api/v1/admin/locations/{bldg['location_id']}",
            headers=headers,
            json={"row_version": 1, "parent_id": bldg["location_id"]},
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/v1/admin/locations/{bldg['location_id']}",
            headers=headers,
            json={"row_version": 1, "parent_id": zone["location_id"]},
        ).status_code
        == 400
    )

    # Tree structure contains nested SITE -> BUILDING -> FLOOR -> ZONE
    list_res = client.get("/api/v1/admin/locations")
    assert list_res.status_code == 200
    tree = list_res.json()["tree"]
    assert len(tree) == 1
    assert tree[0]["location_id"] == str(SEED_LOCATION_ID)
    assert (
        tree[0]["children"][0]["children"][0]["children"][0]["location_id"] == zone["location_id"]
    )

    # Optimistic locking: update increments row_version, stale row_version -> 409 CONFLICT
    upd_ok = client.patch(
        f"/api/v1/admin/locations/{zone['location_id']}",
        headers=headers,
        json={"row_version": 1, "name": "Lobby Zone Updated"},
    )
    assert upd_ok.status_code == 200
    assert upd_ok.json()["row_version"] == 2
    assert upd_ok.json()["name"] == "Lobby Zone Updated"

    upd_stale = client.patch(
        f"/api/v1/admin/locations/{zone['location_id']}",
        headers=headers,
        json={"row_version": 1, "name": "Stale Overwrite"},
    )
    assert upd_stale.status_code == 409
    assert upd_stale.json()["error"]["code"] == "CONFLICT"

    # Cannot archive parent with active child or active AP -> 409 CONFLICT
    arch_parent = client.post(
        f"/api/v1/admin/locations/{floor['location_id']}/archive",
        headers=headers,
        json={"row_version": 1},
    )
    assert arch_parent.status_code == 409
    assert arch_parent.json()["error"]["code"] == "CONFLICT"

    arch_site = client.post(
        f"/api/v1/admin/locations/{SEED_LOCATION_ID}/archive",
        headers=headers,
        json={"row_version": 1},
    )
    assert arch_site.status_code == 409

    # Archive leaf zone succeeds and remains readable (soft delete)
    arch_zone = client.post(
        f"/api/v1/admin/locations/{zone['location_id']}/archive",
        headers=headers,
        json={
            "row_version": 2,
            "reason": "Renovation complete",
            "snapshot_ref": "swm-db-cp2-20261230-0815Z-01",
        },
    )
    assert arch_zone.status_code == 200
    assert arch_zone.json()["status"] == "ARCHIVED"
    assert arch_zone.json()["row_version"] == 3
    assert client.get(f"/api/v1/admin/locations/{zone['location_id']}").status_code == 200

    # include_archived=false hides archived node
    active_only = client.get("/api/v1/admin/locations", params={"include_archived": "false"})
    assert active_only.status_code == 200
    assert zone["location_id"] not in {i["location_id"] for i in active_only.json()["items"]}

    # Hard delete route does not exist -> 405 Method Not Allowed
    assert (
        client.delete(
            f"/api/v1/admin/locations/{zone['location_id']}",
            headers=headers,
        ).status_code
        == 405
    )

    # Audit log captured snapshot_ref
    loc_audits = [e for e in h["audit"].events if e["resource_type"] == "location"]
    assert any(
        e["detail"].get("snapshot_ref") == "swm-db-cp2-20261230-0800Z-01" for e in loc_audits
    )


def test_tenant_isolation_and_location_scope_enforcement() -> None:
    allowed_bldg_id = uuid.UUID("00000000-0000-4000-8000-000000000221")
    forbidden_bldg_id = uuid.UUID("00000000-0000-4000-8000-000000000222")
    allowed_ap_id = uuid.UUID("00000000-0000-4000-8000-000000000321")
    forbidden_ap_id = uuid.UUID("00000000-0000-4000-8000-000000000322")

    h = _build_harness(
        scoped_location_ids=[allowed_bldg_id],
        extra_locations=[
            _seed_location(
                location_id=allowed_bldg_id,
                parent_id=SEED_LOCATION_ID,
                location_code="bldg-allowed",
                name="Allowed Bldg",
                location_type=LocationType.BUILDING,
            ),
            _seed_location(
                location_id=forbidden_bldg_id,
                parent_id=SEED_LOCATION_ID,
                location_code="bldg-forbidden",
                name="Forbidden Bldg",
                location_type=LocationType.BUILDING,
            ),
        ],
        extra_aps=[
            _seed_ap(
                ap_id=allowed_ap_id,
                location_id=allowed_bldg_id,
                ap_identifier="ap-allowed-01",
            ),
            _seed_ap(
                ap_id=forbidden_ap_id,
                location_id=forbidden_bldg_id,
                ap_identifier="ap-forbidden-01",
            ),
        ],
    )
    client: TestClient = h["client"]
    headers = _login(client, "scoped@example.com")

    # Cross-tenant resources return 404 (never leak existence)
    assert client.get(f"/api/v1/admin/locations/{_OTHER_LOCATION_ID}").status_code == 404
    assert client.get(f"/api/v1/admin/access-points/{_OTHER_AP_ID}").status_code == 404
    assert client.get(f"/api/v1/admin/access-points/{_OTHER_AP_ID}/sessions").status_code == 404

    # Scoped user sees only authorized location and AP
    locs = client.get("/api/v1/admin/locations").json()
    assert [item["location_id"] for item in locs["items"]] == [str(allowed_bldg_id)]
    aps = client.get("/api/v1/admin/access-points").json()
    assert [ap["ap_id"] for ap in aps] == [str(allowed_ap_id)]

    # Direct access outside scope returns 403
    assert client.get(f"/api/v1/admin/locations/{forbidden_bldg_id}").status_code == 403
    assert client.get(f"/api/v1/admin/access-points/{forbidden_ap_id}").status_code == 403
    assert client.get(f"/api/v1/admin/access-points/{forbidden_ap_id}/sessions").status_code == 403

    # Scoped user cannot create root location
    root_res = client.post(
        "/api/v1/admin/locations",
        headers=headers,
        json={"location_code": "root-denied", "name": "Denied", "type": "SITE"},
    )
    assert root_res.status_code == 403


def test_access_point_soft_crud_capability_matrix_and_redaction() -> None:
    h = _build_harness(allow_mock_adapter=False)
    client: TestClient = h["client"]
    headers = _login(client, "admin@example.com")

    # Vendors catalog comes strictly from AdapterRegistry (mock excluded in non-mock runtime)
    vendors_res = client.get("/api/v1/admin/vendors")
    assert vendors_res.status_code == 200
    vendors = vendors_res.json()
    vendor_codes = [v["vendor_code"] for v in vendors]
    assert "hpe_instant_on" in vendor_codes
    assert "mock" not in vendor_codes

    # Unsupported / disallowed vendor_code rejected -> 400
    assert (
        client.post(
            "/api/v1/admin/access-points",
            headers=headers,
            json={
                "location_id": str(SEED_LOCATION_ID),
                "vendor_code": "mock",
                "ap_identifier": "ap-mock-01",
                "allowed_grant_hosts_json": ["captive-2022.aio.cloudauth.net"],
            },
        ).status_code
        == 400
    )

    # Unsafe allowlist entries rejected -> 400
    for bad_hosts in (
        ["http://captive-2022.aio.cloudauth.net"],
        ["192.0.2.10"],
        ["*.cloudauth.net"],
        ["https://captive-2022.aio.cloudauth.net/login"],
    ):
        bad = client.post(
            "/api/v1/admin/access-points",
            headers=headers,
            json={
                "location_id": str(SEED_LOCATION_ID),
                "vendor_code": "hpe_instant_on",
                "ap_identifier": "ap-bad-host",
                "allowed_grant_hosts_json": bad_hosts,
            },
        )
        assert bad.status_code == 400

    # Raw MAC in ap_mac_hash rejected -> 400
    assert (
        client.post(
            "/api/v1/admin/access-points",
            headers=headers,
            json={
                "location_id": str(SEED_LOCATION_ID),
                "vendor_code": "hpe_instant_on",
                "ap_identifier": "ap-bad-hash",
                "ap_mac_hash": "AA:BB:CC:DD:EE:FF",
                "allowed_grant_hosts_json": ["captive-2022.aio.cloudauth.net"],
            },
        ).status_code
        == 400
    )

    # Valid create with ap_mac hashes in memory, masks output, never exposes raw MAC/secret
    raw_mac = "02:AA:BB:11:22:33"
    create_res = client.post(
        "/api/v1/admin/access-points",
        headers=headers,
        json={
            "location_id": str(SEED_LOCATION_ID),
            "vendor_code": "hpe_instant_on",
            "model_code": "AP22-RW",
            "ap_identifier": "ctin-lab-ap22-02",
            "ap_mac": raw_mac,
            "ssid_map": {"#CTIN-Lab-DemoBasic": "basic"},
            "allowed_grant_hosts_json": ["captive-2022.aio.cloudauth.net"],
            "snapshot_ref": "swm-ap22-cp2-20261230-0800Z-01",
        },
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert raw_mac not in create_res.text
    assert "radius_shared_secret" not in create_res.text.lower()
    assert created["has_ap_mac_hash"] is True
    assert created["ap_mac_hash_masked"].startswith("v1:")
    assert "..." in created["ap_mac_hash_masked"]
    assert created["health_state"] == "UNKNOWN"
    assert created["telemetry_capability_state"] == "UNKNOWN"
    assert created["row_version"] == 1

    # Capability matrix truth check (INV-3)
    cap_res = client.get(f"/api/v1/admin/access-points/{created['ap_id']}/capabilities")
    assert cap_res.status_code == 200
    caps = cap_res.json()
    assert caps["tier1"]["build_grant_action"] == CapabilityState.SUPPORTED.value
    assert caps["tier2"]["provision"] == CapabilityState.UNSUPPORTED.value
    assert caps["tier2"]["disconnect_session"] == CapabilityState.UNSUPPORTED.value
    assert caps["tier2"]["fetch_telemetry"] == CapabilityState.UNKNOWN.value
    assert all(enabled is False for enabled in caps["tier2_actions_enabled"].values())
    assert caps["manual_runbook_required"] is True
    assert "07-snapshot-rollback-and-recovery-strategy.md#3.1" in caps["runbook_ref"]

    # Update increments row_version; stale row_version -> 409 CONFLICT
    upd = client.patch(
        f"/api/v1/admin/access-points/{created['ap_id']}",
        headers=headers,
        json={"row_version": 1, "status": "MAINTENANCE"},
    )
    assert upd.status_code == 200
    assert upd.json()["row_version"] == 2
    assert upd.json()["status"] == "MAINTENANCE"

    stale = client.patch(
        f"/api/v1/admin/access-points/{created['ap_id']}",
        headers=headers,
        json={"row_version": 1, "status": "ACTIVE"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "CONFLICT"

    # Soft retire succeeds and remains readable; DELETE -> 405
    retire = client.post(
        f"/api/v1/admin/access-points/{created['ap_id']}/retire",
        headers=headers,
        json={"row_version": 2, "reason": "Decommissioned"},
    )
    assert retire.status_code == 200
    assert retire.json()["status"] == "RETIRED"
    assert retire.json()["row_version"] == 3
    assert client.get(f"/api/v1/admin/access-points/{created['ap_id']}").status_code == 200
    assert (
        client.delete(
            f"/api/v1/admin/access-points/{created['ap_id']}",
            headers=headers,
        ).status_code
        == 405
    )

    # Audit log never contains raw MAC
    ap_audits = [e for e in h["audit"].events if e["resource_type"] == "access_point"]
    assert ap_audits
    assert all(raw_mac not in str(e["detail"]) for e in ap_audits)


def test_radius_observation_and_stale_threshold_960s() -> None:
    s_pending = NmsSessionRecord(
        session_id=uuid.uuid4(),
        tenant_id=SEED_TENANT_ID,
        attempt_id=uuid.uuid4(),
        ap_id=SEED_AP22_ID,
        lifecycle_state=SessionLifecycleState.PENDING,
        observation_state=SessionObservationState.UNKNOWN,
        started_at=None,
        ended_at=None,
        last_observed_at=None,
        created_at=_BASE_TIME - timedelta(seconds=120),
        updated_at=_BASE_TIME - timedelta(seconds=120),
    )
    s_active_900 = NmsSessionRecord(
        session_id=uuid.uuid4(),
        tenant_id=SEED_TENANT_ID,
        attempt_id=uuid.uuid4(),
        ap_id=SEED_AP22_ID,
        external_session_id="acct-900",
        lifecycle_state=SessionLifecycleState.ACTIVE,
        observation_state=SessionObservationState.FRESH,
        started_at=_BASE_TIME - timedelta(seconds=900),
        ended_at=None,
        last_observed_at=_BASE_TIME - timedelta(seconds=900),
        created_at=_BASE_TIME - timedelta(seconds=905),
        updated_at=_BASE_TIME - timedelta(seconds=900),
    )
    s_active_960 = NmsSessionRecord(
        session_id=uuid.uuid4(),
        tenant_id=SEED_TENANT_ID,
        attempt_id=uuid.uuid4(),
        ap_id=SEED_AP22_ID,
        external_session_id="acct-960",
        lifecycle_state=SessionLifecycleState.ACTIVE,
        observation_state=SessionObservationState.FRESH,
        started_at=_BASE_TIME - timedelta(seconds=960),
        ended_at=None,
        last_observed_at=_BASE_TIME - timedelta(seconds=960),
        created_at=_BASE_TIME - timedelta(seconds=965),
        updated_at=_BASE_TIME - timedelta(seconds=960),
    )
    s_active_961 = NmsSessionRecord(
        session_id=uuid.uuid4(),
        tenant_id=SEED_TENANT_ID,
        attempt_id=uuid.uuid4(),
        ap_id=SEED_AP22_ID,
        external_session_id="acct-961",
        lifecycle_state=SessionLifecycleState.ACTIVE,
        observation_state=SessionObservationState.FRESH,
        started_at=_BASE_TIME - timedelta(seconds=961),
        ended_at=None,
        last_observed_at=_BASE_TIME - timedelta(seconds=961),
        created_at=_BASE_TIME - timedelta(seconds=970),
        updated_at=_BASE_TIME - timedelta(seconds=961),
    )
    s_ended = NmsSessionRecord(
        session_id=uuid.uuid4(),
        tenant_id=SEED_TENANT_ID,
        attempt_id=uuid.uuid4(),
        ap_id=SEED_AP22_ID,
        external_session_id="acct-ended",
        lifecycle_state=SessionLifecycleState.ENDED,
        observation_state=SessionObservationState.FRESH,
        started_at=_BASE_TIME - timedelta(seconds=1800),
        ended_at=_BASE_TIME - timedelta(seconds=1200),
        last_observed_at=_BASE_TIME - timedelta(seconds=1200),
        end_reason="Session-Timeout",
        created_at=_BASE_TIME - timedelta(seconds=1805),
        updated_at=_BASE_TIME - timedelta(seconds=1200),
    )

    h = _build_harness(
        stale_seconds=960,
        extra_aps=[],
        sessions=[s_pending, s_active_900, s_active_960, s_active_961, s_ended],
    )
    client: TestClient = h["client"]
    _login(client, "admin@example.com")

    res = client.get(f"/api/v1/admin/access-points/{SEED_AP22_ID}/sessions")
    assert res.status_code == 200
    body = res.json()

    # Device-level AP observation stays UNKNOWN even with RADIUS last_observed_at populated
    ap_obs = body["ap_observation"]
    assert ap_obs["health_state"] == "UNKNOWN"
    assert ap_obs["telemetry_capability_state"] == "UNKNOWN"
    assert ap_obs["last_observed_at"] == (_BASE_TIME - timedelta(seconds=900)).isoformat().replace(
        "+00:00", "Z"
    )
    assert body["stale_threshold_seconds"] == 960
    assert body["total"] == 5

    by_id = {item["session_id"]: item for item in body["items"]}

    assert by_id[str(s_pending.session_id)]["lifecycle_state"] == "PENDING"
    assert by_id[str(s_pending.session_id)]["observation_state"] == "UNKNOWN"

    assert by_id[str(s_active_900.session_id)]["lifecycle_state"] == "ACTIVE"
    assert by_id[str(s_active_900.session_id)]["observation_state"] == "FRESH"
    assert by_id[str(s_active_900.session_id)]["observation_age_seconds"] == 900

    assert by_id[str(s_active_960.session_id)]["lifecycle_state"] == "ACTIVE"
    assert by_id[str(s_active_960.session_id)]["observation_state"] == "FRESH"
    assert by_id[str(s_active_960.session_id)]["observation_age_seconds"] == 960

    # Strictly > 960s => STALE while lifecycle_state REMAINS ACTIVE (INV-1)
    assert by_id[str(s_active_961.session_id)]["lifecycle_state"] == "ACTIVE"
    assert by_id[str(s_active_961.session_id)]["observation_state"] == "STALE"
    assert by_id[str(s_active_961.session_id)]["observation_age_seconds"] == 961

    assert by_id[str(s_ended.session_id)]["lifecycle_state"] == "ENDED"
    assert by_id[str(s_ended.session_id)]["observation_state"] == "FRESH"

    # Filter by computed observation_state=STALE returns only s_active_961
    stale_only = client.get(
        f"/api/v1/admin/access-points/{SEED_AP22_ID}/sessions",
        params={"observation_state": "STALE"},
    )
    assert stale_only.status_code == 200
    assert [i["session_id"] for i in stale_only.json()["items"]] == [str(s_active_961.session_id)]


@pytest.mark.asyncio
async def test_sqlalchemy_nms_inventory_repository_queries_and_fail_closed() -> None:
    obs_stmt = SqlAlchemyNmsInventoryRepository.build_access_point_with_observed_query(
        SEED_TENANT_ID, ap_id=SEED_AP22_ID
    )
    compiled_obs = str(
        obs_stmt.compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
    )
    assert "max(network_sessions.last_observed_at)" in compiled_obs.lower()
    assert "left outer join" in compiled_obs.lower()

    upd_loc_stmt = SqlAlchemyNmsInventoryRepository.build_location_update_statement(
        SEED_TENANT_ID,
        SEED_LOCATION_ID,
        expected_row_version=2,
        values={"name": "Updated"},
    )
    compiled_loc = str(
        upd_loc_stmt.compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
    )
    assert "row_version =" in compiled_loc
    assert "returning" in compiled_loc.lower()

    upd_ap_stmt = SqlAlchemyNmsInventoryRepository.build_access_point_update_statement(
        SEED_TENANT_ID,
        SEED_AP22_ID,
        expected_row_version=3,
        values={"status": "MAINTENANCE"},
    )
    compiled_ap = str(
        upd_ap_stmt.compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
    )
    assert "row_version =" in compiled_ap
    assert "returning" in compiled_ap.lower()

    mock_session = AsyncMock()
    mock_session.scalars.side_effect = OperationalError("SELECT 1", {}, Exception("db down"))
    repo = SqlAlchemyNmsInventoryRepository(mock_session)
    with pytest.raises(FailClosedError) as exc_info:
        await repo.list_locations(SEED_TENANT_ID)
    assert exc_info.value.rollback_required is True
