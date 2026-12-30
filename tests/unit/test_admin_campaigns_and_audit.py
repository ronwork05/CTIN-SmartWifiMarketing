"""CP2-07 tests: remote redirect revisions, dual HTTPS allowlists, audit logs, and QA-06."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.conftest import (
    TEST_AAA_TOKEN,
    TEST_APP_SECRET,
    TEST_CSRF_SECRET,
    TEST_MAC_PEPPER,
    make_dev_settings,
)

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
from swm.db.enums import (
    AdminPermission,
    ApHealthState,
    ApStatus,
    AuditOutcome,
    CampaignRevisionStatus,
    CampaignStatus,
    LocationStatus,
    LocationType,
    MembershipStatus,
    TenantStatus,
    UserStatus,
)
from swm.db.seed import (
    SEED_ACTIVATED_AT,
    SEED_ALLOWED_GRANT_HOSTS,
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
    SEED_TENANT_ID,
)
from swm.db.session import create_async_engine_from_url, create_session_factory
from swm.main import create_app
from swm.modules.analytics.audit import AuditLogger
from swm.modules.analytics.repository import (
    InMemoryAuditLogRepository,
    SqlAlchemyAuditLogRepository,
)
from swm.modules.cms import (
    CampaignRecordData,
    CampaignRevisionRecordData,
    CmsAdminService,
    InMemoryCmsAdminRepository,
    SqlAlchemyCmsAdminRepository,
)
from swm.modules.nms import (
    AccessPointEntity,
    InMemoryNmsInventoryRepository,
    LocationEntity,
    NmsConfig,
    NmsInventoryService,
)

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
_OTHER_TENANT_ID = uuid.UUID("00000000-0000-4000-8000-000000009999")
_ADMIN_ROLE_ID = uuid.UUID("00000000-0000-4000-8000-000000000701")
_VIEWER_ROLE_ID = uuid.UUID("00000000-0000-4000-8000-000000000702")
_ADMIN_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000801")
_VIEWER_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000802")
_PASSWORD = "StrongBatch3Password!2026"
_NOW = datetime(2026, 12, 30, 9, 0, 0, tzinfo=UTC)


def _build_test_client() -> tuple[
    TestClient, InMemoryAuditLogRepository, InMemoryCmsAdminRepository
]:
    settings = make_dev_settings(allow_mock_adapter=False)
    registry = build_default_registry(settings)
    audit_repo = InMemoryAuditLogRepository()
    audit_logger = AuditLogger(audit_repo, clock=lambda: _NOW)

    auth_config = AuthConfig(cookie_secure=True, mfa_enabled=False)
    auth_repo = InMemoryAuthRepository(
        users=[
            UserRecord(
                user_id=_ADMIN_USER_ID,
                email="admin@example.com",
                display_name="Tenant Admin",
                password_hash=hash_password(_PASSWORD),
                status=UserStatus.ACTIVE,
                auth_version=1,
            ),
            UserRecord(
                user_id=_VIEWER_USER_ID,
                email="viewer@example.com",
                display_name="Viewer",
                password_hash=hash_password(_PASSWORD),
                status=UserStatus.ACTIVE,
                auth_version=1,
            ),
        ],
        roles=[
            RoleRecord(
                role_id=_ADMIN_ROLE_ID,
                tenant_id=SEED_TENANT_ID,
                name="tenant_admin",
                permissions=tuple(p.value for p in AdminPermission),
            ),
            RoleRecord(
                role_id=_VIEWER_ROLE_ID,
                tenant_id=SEED_TENANT_ID,
                name="nms_viewer",
                permissions=(AdminPermission.NMS_VIEW.value,),
            ),
        ],
        memberships=[
            MembershipRecord(
                membership_id=uuid.uuid4(),
                tenant_id=SEED_TENANT_ID,
                user_id=_ADMIN_USER_ID,
                role_ids=(_ADMIN_ROLE_ID,),
                location_scope={"all": True},
                status=MembershipStatus.ACTIVE,
                auth_version=1,
            ),
            MembershipRecord(
                membership_id=uuid.uuid4(),
                tenant_id=SEED_TENANT_ID,
                user_id=_VIEWER_USER_ID,
                role_ids=(_VIEWER_ROLE_ID,),
                location_scope={"all": True},
                status=MembershipStatus.ACTIVE,
                auth_version=1,
            ),
        ],
        tenant_statuses={SEED_TENANT_ID: TenantStatus.ACTIVE},
    )
    auth_service = AuthService(
        auth_repo,
        app_signing_key=TEST_APP_SECRET,
        csrf_signing_key=TEST_CSRF_SECRET,
        auth_config=auth_config,
        rate_limiter=LoginRateLimiter(account_limit=20, ip_limit=40, window_seconds=60.0),
        audit_writer=audit_logger,
        clock=lambda: _NOW,
    )

    hpe_profile = registry.get(SEED_AP_VENDOR_CODE).capabilities().model_dump(mode="json")
    nms_repo = InMemoryNmsInventoryRepository(
        locations=[
            LocationEntity(
                location_id=SEED_LOCATION_ID,
                tenant_id=SEED_TENANT_ID,
                location_code=SEED_LOCATION_CODE,
                name="Lab Site",
                type=LocationType.SITE,
                status=LocationStatus.ACTIVE,
                created_at=_NOW,
                updated_at=_NOW,
                row_version=1,
            )
        ],
        access_points=[
            AccessPointEntity(
                ap_id=SEED_AP22_ID,
                tenant_id=SEED_TENANT_ID,
                location_id=SEED_LOCATION_ID,
                vendor_code=SEED_AP_VENDOR_CODE,
                model_code="AP22-RW",
                ap_identifier=SEED_AP_IDENTIFIER,
                ssid_map=dict(SEED_SSID_MAP),
                capability_profile_json=hpe_profile,
                allowed_grant_hosts_json=tuple(SEED_ALLOWED_GRANT_HOSTS),
                adapter_version="0.1.0",
                health_state=ApHealthState.UNKNOWN,
                status=ApStatus.ACTIVE,
                created_at=_NOW,
                updated_at=_NOW,
                row_version=1,
            )
        ],
    )

    cms_repo = InMemoryCmsAdminRepository(
        campaigns=[
            CampaignRecordData(
                campaign_id=SEED_DEFAULT_CAMPAIGN_ID,
                tenant_id=SEED_TENANT_ID,
                name="Default Campaign",
                is_default=True,
                status=CampaignStatus.ACTIVE,
                active_revision_id=SEED_DEFAULT_REVISION_ID,
                created_at=SEED_ACTIVATED_AT,
                updated_at=SEED_ACTIVATED_AT,
                row_version=1,
            )
        ],
        revisions=[
            CampaignRevisionRecordData(
                revision_id=SEED_DEFAULT_REVISION_ID,
                tenant_id=SEED_TENANT_ID,
                campaign_id=SEED_DEFAULT_CAMPAIGN_ID,
                revision_no=1,
                portal_flow_config=dict(SEED_PORTAL_FLOW_CONFIG),
                policy_config=dict(SEED_POLICY_CONFIG),
                schedule_config=dict(SEED_SCHEDULE_CONFIG),
                target_scope_json=dict(SEED_TARGET_SCOPE),
                priority=0,
                activated_at=SEED_ACTIVATED_AT,
                status=CampaignRevisionStatus.PUBLISHED,
                created_at=SEED_ACTIVATED_AT,
            )
        ],
        grant_hosts_by_tenant={SEED_TENANT_ID: SEED_ALLOWED_GRANT_HOSTS},
    )
    cms_service = CmsAdminService(
        cms_repo,
        default_redirect_hosts=("example.com",),
        audit_writer=audit_logger,
        clock=lambda: _NOW,
    )
    nms_service = NmsInventoryService(
        nms_repo,
        registry,
        mac_hash_pepper=TEST_MAC_PEPPER,
        mac_hash_key_version="v1",
        nms_config=NmsConfig(session_stale_seconds=960),
        audit_writer=audit_logger,
        redirect_hosts_provider=cms_service.list_effective_redirect_hosts_for_tenant,
        clock=lambda: _NOW,
    )

    app = create_app(
        settings=settings,
        adapter_registry=registry,
        internal_aaa_token=TEST_AAA_TOKEN,
        manage_db_lifecycle=False,
    )
    app.state.auth_config = auth_config
    app.state.auth_service_provider = lambda: auth_service
    app.state.nms_inventory_service_provider = lambda: nms_service
    app.state.cms_admin_service_provider = lambda: cms_service
    app.state.audit_log_repository_provider = lambda: audit_repo
    return TestClient(app, base_url="https://admin.test"), audit_repo, cms_repo


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": _PASSWORD})
    assert res.status_code == 200
    csrf_val = res.cookies[ADMIN_CSRF_COOKIE_NAME]
    assert res.cookies[ADMIN_SESSION_COOKIE_NAME]
    return {ADMIN_CSRF_HEADER_NAME: csrf_val}


def test_qa06_api_v1_errors_include_no_store_cache_control() -> None:
    client, _audit, _cms = _build_test_client()
    r401 = client.get("/api/v1/auth/me")
    assert r401.status_code == 401
    assert r401.headers.get("cache-control") == "no-store, no-cache, must-revalidate"

    headers = _login(client, "viewer@example.com")
    r403 = client.get("/api/v1/admin/audit-logs")
    assert r403.status_code == 403
    assert r403.headers.get("cache-control") == "no-store, no-cache, must-revalidate"

    r403_csrf = client.post(
        f"/api/v1/admin/campaigns/{SEED_DEFAULT_CAMPAIGN_ID}/redirect-revision",
        json={"row_version": 1, "redirect_after_connect": "https://example.com/new"},
    )
    assert r403_csrf.status_code == 403
    assert r403_csrf.headers.get("cache-control") == "no-store, no-cache, must-revalidate"
    assert headers[ADMIN_CSRF_HEADER_NAME]


def test_tc_cp2_13_redirect_revision_immutable_and_optimistic_lock() -> None:
    client, audit_repo, cms_repo = _build_test_client()
    headers = _login(client, "admin@example.com")

    res = client.post(
        f"/api/v1/admin/campaigns/{SEED_DEFAULT_CAMPAIGN_ID}/redirect-revision",
        headers=headers,
        json={
            "row_version": 1,
            "redirect_after_connect": "https://example.com/promo-v2",
            "snapshot_confirmed": True,
            "snapshot_ref": "swm-db-cp2-20261230-0900Z-01",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["previous_revision_no"] == 1
    assert body["revision"]["revision_no"] == 2
    assert body["revision"]["redirect_after_connect"] == "https://example.com/promo-v2"
    assert body["campaign"]["row_version"] == 2

    # Previous revision must remain untouched / immutable
    revs = client.get(f"/api/v1/admin/campaigns/{SEED_DEFAULT_CAMPAIGN_ID}/revisions").json()
    assert len(revs) == 2
    by_no = {r["revision_no"]: r for r in revs}
    assert by_no[1]["redirect_after_connect"] == "https://example.com/demo-landing"
    assert by_no[2]["redirect_after_connect"] == "https://example.com/promo-v2"

    # Stale row_version -> 409 CONFLICT with no-store
    stale = client.post(
        f"/api/v1/admin/campaigns/{SEED_DEFAULT_CAMPAIGN_ID}/redirect-revision",
        headers=headers,
        json={
            "row_version": 1,
            "redirect_after_connect": "https://example.com/stale",
        },
    )
    assert stale.status_code == 409
    assert stale.headers.get("cache-control") == "no-store, no-cache, must-revalidate"

    # Audit log contains snapshot_ref
    entries, total = asyncio.run(
        audit_repo.list_entries(SEED_TENANT_ID, action="cms.campaign.redirect_revision")
    )
    assert total == 1
    assert entries[0].detail["snapshot_ref"] == "swm-db-cp2-20261230-0900Z-01"
    assert entries[0].detail["snapshot_confirmed"] is True
    assert cms_repo is not None


def test_tc_cp2_13_dual_allowlist_separation_and_https_enforcement() -> None:
    client, _audit, _cms = _build_test_client()
    headers = _login(client, "admin@example.com")

    # Reject http://, bare IP, non-allowlisted host, and grant host in redirect_after_connect
    for bad_url in (
        "http://example.com/insecure",
        "https://198.51.100.10/ip-landing",
        "https://evil.example.org/phish",
        "https://captive-2022.aio.cloudauth.net/grant-leak",
    ):
        r = client.post(
            f"/api/v1/admin/campaigns/{SEED_DEFAULT_CAMPAIGN_ID}/redirect-revision",
            headers=headers,
            json={"row_version": 1, "redirect_after_connect": bad_url},
        )
        assert r.status_code == 400, f"Expected 400 for {bad_url}, got {r.status_code}: {r.text}"

    # Reject Auth Grant host inserted into allowed_redirect_hosts
    bad_redirect_allowlist = client.put(
        "/api/v1/admin/allowlists/redirect-hosts",
        headers=headers,
        json={"allowed_redirect_hosts": ["example.com", "captive-2022.aio.cloudauth.net"]},
    )
    assert bad_redirect_allowlist.status_code == 400

    # Reject marketing/landing host inserted into AP allowed_grant_hosts_json
    bad_grant_hosts = client.patch(
        f"/api/v1/admin/access-points/{SEED_AP22_ID}",
        headers=headers,
        json={"row_version": 1, "allowed_grant_hosts_json": ["example.com"]},
    )
    assert bad_grant_hosts.status_code == 400

    # Valid update of landing allowlist succeeds and records snapshot_ref
    ok_allowlist = client.put(
        "/api/v1/admin/allowlists/redirect-hosts",
        headers=headers,
        json={
            "allowed_redirect_hosts": ["example.com", "landing.example.org"],
            "snapshot_confirmed": True,
            "snapshot_ref": "swm-net-cp2-20261230-0905Z-01",
        },
    )
    assert ok_allowlist.status_code == 200
    assert ok_allowlist.json()["allowed_redirect_hosts"] == ["example.com", "landing.example.org"]

    dual = client.get("/api/v1/admin/allowlists")
    assert dual.status_code == 200
    assert "landing.example.org" in dual.json()["redirect_allowlist"]["allowed_redirect_hosts"]
    assert (
        "captive-2022.aio.cloudauth.net"
        in (dual.json()["grant_allowlists"][0]["allowed_grant_hosts_json"])
    )


def test_admin_audit_logs_rbac_tenant_isolation_masking_and_snapshot_filter() -> None:
    client, audit_repo, _cms = _build_test_client()
    # Seed one other-tenant row and one masked secret row
    asyncio.run(
        AuditLogger(audit_repo, clock=lambda: _NOW).log(
            actor_id="other-admin",
            action="cms.campaign.redirect_revision",
            resource_type="campaign",
            outcome=AuditOutcome.SUCCESS,
            tenant_id=_OTHER_TENANT_ID,
            detail={"snapshot_ref": "other-tenant-snap"},
        )
    )
    asyncio.run(
        AuditLogger(audit_repo, clock=lambda: _NOW).log(
            actor_id="admin-1",
            action="nms.access_point.update",
            resource_type="access_point",
            outcome=AuditOutcome.SUCCESS,
            tenant_id=SEED_TENANT_ID,
            detail={
                "snapshot_ref": "swm-ap22-cp2-20261230-0910Z-01",
                "shared_secret": "super-secret-value-must-mask",
            },
        )
    )

    _login(client, "admin@example.com")
    res = client.get("/api/v1/admin/audit-logs", params={"snapshot_only": "true"})
    assert res.status_code == 200
    page = res.json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["snapshot_ref"] == "swm-ap22-cp2-20261230-0910Z-01"
    assert "super-secret-value-must-mask" not in str(item["detail"])

    # Viewer lacks audit.view -> 403
    _login(client, "viewer@example.com")
    denied = client.get("/api/v1/admin/audit-logs")
    assert denied.status_code == 403


_LIVE_DB_URL = os.environ.get("SWM_TEST_DATABASE_URL", "").strip()
live_pg = pytest.mark.skipif(
    not _LIVE_DB_URL,
    reason="Live PostgreSQL 16 test requires SWM_TEST_DATABASE_URL",
)


@live_pg
def test_live_pg16_redirect_revision_and_audit_logs() -> None:
    from swm.core.auth_rbac import AdminPrincipal, LocationScope
    from swm.modules.cms.admin_models import CampaignRevisionRecordData

    db_name = _LIVE_DB_URL.rsplit("/", 1)[-1].split("?", 1)[0].lower()
    if "test" not in db_name:
        pytest.fail("Refusing to run live test on a database name without 'test'.")

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", _LIVE_DB_URL)
    command.upgrade(cfg, "head")

    async def _run() -> None:
        engine: AsyncEngine = create_async_engine_from_url(_LIVE_DB_URL)
        try:
            session_factory = create_session_factory(engine)
            async with session_factory() as session:
                cms_repo = SqlAlchemyCmsAdminRepository(session)
                audit_repo = SqlAlchemyAuditLogRepository(session)
                audit_logger = AuditLogger(audit_repo, clock=lambda: _NOW)
                svc = CmsAdminService(
                    cms_repo,
                    default_redirect_hosts=("example.com",),
                    audit_writer=audit_logger,
                    clock=lambda: _NOW,
                )
                principal = AdminPrincipal(
                    user_id=_ADMIN_USER_ID,
                    email="admin@example.com",
                    display_name="PG Admin",
                    tenant_id=SEED_TENANT_ID,
                    membership_id=uuid.uuid4(),
                    roles=("tenant_admin",),
                    permissions=frozenset(p.value for p in AdminPermission),
                    location_scope=LocationScope(all=True, location_ids=()),
                    user_auth_version=1,
                    membership_auth_version=1,
                    session_jti="jti-pg-batch3",
                )
                result = await svc.publish_redirect_revision(
                    principal,
                    SEED_DEFAULT_CAMPAIGN_ID,
                    row_version=1,
                    redirect_after_connect="https://example.com/pg-test",
                    snapshot_confirmed=True,
                    snapshot_ref="swm-db-pg-test-01",
                )
                assert result.revision.revision_no >= 2
                assert isinstance(
                    CampaignRevisionRecordData(
                        revision_id=result.revision.revision_id,
                        tenant_id=SEED_TENANT_ID,
                        campaign_id=SEED_DEFAULT_CAMPAIGN_ID,
                        revision_no=result.revision.revision_no,
                        status=result.revision.status,
                        created_at=result.revision.created_at,
                    ),
                    CampaignRevisionRecordData,
                )
                rows, total = await audit_repo.list_entries(
                    SEED_TENANT_ID,
                    action="cms.campaign.redirect_revision",
                    snapshot_only=True,
                )
                assert total >= 1
                assert rows[0].detail.get("snapshot_ref") == "swm-db-pg-test-01"
                await session.rollback()
        finally:
            await engine.dispose()

    asyncio.run(_run())


def test_entry_context_validates_redirect_after_connect() -> None:
    from pydantic import ValidationError as PydanticValidationError

    from swm.adapters.base import EntryContext

    ok = EntryContext(
        vendor_code="hpe_instant_on",
        ap_identifier="ap-test",
        client_mac="02:00:00:00:00:01",
        redirect_after_connect="https://example.com/cp2-09-live-test",
    )
    assert ok.redirect_after_connect == "https://example.com/cp2-09-live-test"

    none_ctx = EntryContext(
        vendor_code="hpe_instant_on",
        ap_identifier="ap-test",
        client_mac="02:00:00:00:00:01",
        redirect_after_connect="   ",
    )
    assert none_ctx.redirect_after_connect is None

    for bad_url in (
        "http://example.com/insecure",
        "https://192.0.2.10/ip-literal",
        "https://user:pass@example.com/creds",
        "https://example.com/has space",
    ):
        with pytest.raises(PydanticValidationError):
            EntryContext(
                vendor_code="hpe_instant_on",
                ap_identifier="ap-test",
                client_mac="02:00:00:00:00:01",
                redirect_after_connect=bad_url,
            )


def test_hpe_adapter_emits_url_field_only_when_redirect_set() -> None:
    from swm.adapters.base import EntryContext, validate_https_grant_url
    from swm.adapters.hpe_instant_on import HpeInstantOnAdapter

    adapter = HpeInstantOnAdapter(mac_hash_salt=TEST_MAC_PEPPER, mac_hash_key_version="v1")
    target = validate_https_grant_url(
        "https://captive-2022.aio.cloudauth.net/cgi-bin/login",
        ["captive-2022.aio.cloudauth.net"],
    )

    ctx_without = EntryContext(
        vendor_code="hpe_instant_on",
        ap_identifier="ctin-lab-ap22-01",
        client_mac="02:00:00:00:00:01",
    )
    action_without = adapter.build_grant_action(ctx_without, target, "att-1:tok-1")
    assert "url" not in action_without.fields
    assert action_without.fields["cmd"] == "authenticate"

    ctx_with = EntryContext(
        vendor_code="hpe_instant_on",
        ap_identifier="ctin-lab-ap22-01",
        client_mac="02:00:00:00:00:01",
        redirect_after_connect="https://example.com/cp2-09-live-test",
    )
    action_with = adapter.build_grant_action(ctx_with, target, "att-1:tok-1")
    assert action_with.fields["url"] == "https://example.com/cp2-09-live-test"


def test_portal_decision_propagates_v2_redirect_into_grant_html() -> None:
    from swm.core.crypto import hash_mac
    from swm.modules.analytics.ingest import EventIngest
    from swm.modules.analytics.repository import InMemoryAnalyticsEventRepository
    from swm.modules.cms.models import CampaignCandidateRecord
    from swm.modules.cms.resolver import CampaignResolver
    from swm.modules.delivery import (
        InMemoryDeliveryRepository,
        PortalDecisionChoice,
        PortalDecisionInput,
        PortalService,
    )
    from swm.modules.nms.models import (
        AccessPointRecord,
        ApBindingBundle,
        LocationRecord,
        TenantRecord,
    )
    from swm.modules.nms.service import ApRegistry

    settings = make_dev_settings(allow_mock_adapter=False)
    registry = build_default_registry(settings)
    ap_mac_raw = "02:aa:bb:cc:dd:ee"
    ap_mac_hashed = hash_mac(ap_mac_raw, TEST_MAC_PEPPER, key_version="v1")

    tenant_rec = TenantRecord(
        tenant_id=SEED_TENANT_ID,
        tenant_code="ctin-lab-tenant",
        status=TenantStatus.ACTIVE,
        timezone="Asia/Ho_Chi_Minh",
        locale="vi-VN",
        mac_hash_key_ref="env:SWM_MAC_HASH_PEPPER:v1",
    )
    location_rec = LocationRecord(
        location_id=SEED_LOCATION_ID,
        tenant_id=SEED_TENANT_ID,
        parent_id=None,
        location_code=SEED_LOCATION_CODE,
        type=LocationType.SITE,
        timezone="Asia/Ho_Chi_Minh",
        status=LocationStatus.ACTIVE,
    )
    ap_rec = AccessPointRecord(
        ap_id=SEED_AP22_ID,
        tenant_id=SEED_TENANT_ID,
        location_id=SEED_LOCATION_ID,
        vendor_code=SEED_AP_VENDOR_CODE,
        ap_identifier=SEED_AP_IDENTIFIER,
        ap_mac_hash=ap_mac_hashed,
        ssid_map=dict(SEED_SSID_MAP),
        allowed_grant_hosts_json=list(SEED_ALLOWED_GRANT_HOSTS),
        status=ApStatus.ACTIVE,
    )

    class _StaticApRepo:
        async def find_by_vendor_and_identifier(
            self, vendor_code: str, ap_identifier: str
        ) -> list[ApBindingBundle]:
            if vendor_code == SEED_AP_VENDOR_CODE and ap_identifier == SEED_AP_IDENTIFIER:
                return [
                    ApBindingBundle(
                        tenant=tenant_rec,
                        location=location_rec,
                        access_point=ap_rec,
                    )
                ]
            return []

        async def get_location_ancestors(
            self, tenant_id: uuid.UUID, location_id: uuid.UUID
        ) -> list[LocationRecord]:
            if tenant_id == SEED_TENANT_ID and location_id == SEED_LOCATION_ID:
                return [location_rec]
            return []

    v2_redirect = "https://example.com/cp2-09-live-test"
    v2_flow = dict(SEED_PORTAL_FLOW_CONFIG)
    v2_flow["redirect_after_connect"] = v2_redirect

    class _StaticCampaignRepo:
        async def list_active_candidates(
            self, tenant_id: uuid.UUID
        ) -> list[CampaignCandidateRecord]:
            assert tenant_id == SEED_TENANT_ID
            return [
                CampaignCandidateRecord(
                    tenant_id=SEED_TENANT_ID,
                    campaign_id=SEED_DEFAULT_CAMPAIGN_ID,
                    campaign_name="Default Campaign",
                    is_default=True,
                    campaign_status=CampaignStatus.ACTIVE,
                    revision_id=uuid.uuid4(),
                    revision_no=2,
                    revision_status=CampaignRevisionStatus.PUBLISHED,
                    priority=0,
                    activated_at=SEED_ACTIVATED_AT,
                    portal_flow_config=v2_flow,
                    policy_config=dict(SEED_POLICY_CONFIG),
                    schedule_config=dict(SEED_SCHEDULE_CONFIG),
                    target_scope_json=dict(SEED_TARGET_SCOPE),
                )
            ]

    delivery_repo = InMemoryDeliveryRepository()
    portal_service = PortalService(
        repository=delivery_repo,
        adapter_registry=registry,
        ap_registry=ApRegistry(_StaticApRepo()),
        campaign_resolver=CampaignResolver(_StaticCampaignRepo()),
        event_ingest=EventIngest(InMemoryAnalyticsEventRepository(), clock=lambda: _NOW),
        app_secret_key=TEST_CSRF_SECRET,
        mac_hash_pepper=TEST_MAC_PEPPER,
        mac_hash_key_version="v1",
        clock=lambda: _NOW,
    )

    async def _run_portal() -> None:
        entry = await portal_service.enter(
            {
                "cmd": "login",
                "mac": "02:11:22:33:44:55",
                "network": "#CTIN-Lab-DemoBasic",
                "ip": "192.0.2.50",
                "apmac": ap_mac_raw,
                "site": SEED_AP_IDENTIFIER,
                "post": "captive-2022.aio.cloudauth.net",
                "url": "https://example.com/client-initial",
            },
            {},
        )
        decision = await portal_service.decide(
            PortalDecisionInput(
                attempt_id=entry.attempt_id,
                attempt_token=entry.attempt_token,
                csrf_token=entry.csrf_token,
                decision=PortalDecisionChoice.ACCEPT,
            )
        )
        assert decision.grant_action is not None
        assert decision.grant_action.fields["url"] == v2_redirect

    asyncio.run(_run_portal())

    # Verify rendered /portal/decision HTML contains the hidden url input.
    from swm.api.deps import create_portal_templates

    templates = create_portal_templates()
    tmpl = templates.env.get_template("cp1_grant_post.html")
    rendered = tmpl.render(
        attempt_id=str(uuid.uuid4()),
        target={"url": "https://captive-2022.aio.cloudauth.net/cgi-bin/login"},
        fields={
            "cmd": "authenticate",
            "user": "att-1",
            "password": "tok-1",
            "url": v2_redirect,
        },
    )
    assert f'<input type="hidden" name="url" value="{v2_redirect}">' in rendered
