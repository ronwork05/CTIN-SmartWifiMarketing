"""Unit and API tests for CP2-01 Auth, Argon2id, Cookies, CSRF, revocation, MFA, and RBAC."""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import SecretStr
from tests.conftest import (
    TEST_APP_SECRET,
    TEST_CSRF_SECRET,
    MutableClock,
    make_dev_settings,
)

from swm.api.v1.auth import require_permissions
from swm.config import AppEnv, Settings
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
    resolve_auth_config,
)
from swm.core.auth_ratelimit import LoginRateLimiter
from swm.core.auth_rbac import AdminPrincipal, LocationScope
from swm.core.auth_security import (
    generate_totp_code,
    hash_password,
    is_valid_argon2id_phc,
    verify_admin_csrf_double_submit,
    verify_password,
    verify_session_token,
)
from swm.core.crypto import AesGcmCipher
from swm.core.errors import ForbiddenError
from swm.db.enums import (
    AdminPermission,
    AuditOutcome,
    MembershipStatus,
    SystemRoleName,
    TenantStatus,
    UserStatus,
)
from swm.db.seed import SEED_LOCATION_ID, SEED_TENANT_ID
from swm.db.seed_cp2 import SEED_ROLE_NMS_OPERATOR_ID, SEED_ROLE_TENANT_ADMIN_ID
from swm.main import create_app

_TOTP_BASE32_KEY = "JBSWY3DPEHPK3PXP"
_OTHER_TENANT_ID = uuid.UUID("00000000-0000-4000-8000-000000009999")
_CHILD_LOC_ID = uuid.UUID("00000000-0000-4000-8000-000000000202")
_OUTSIDE_LOC_ID = uuid.UUID("00000000-0000-4000-8000-000000000299")


class _RecordingAuditWriter:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def log(self, **kwargs: Any) -> None:
        self.events.append(kwargs)


def _build_auth_harness(
    *,
    mfa_enabled: bool = False,
    cookie_secure: bool = True,
    account_limit: int = 5,
    ip_limit: int = 20,
    user_mfa_enrolled: bool = False,
    user_status: UserStatus = UserStatus.ACTIVE,
    membership_status: MembershipStatus = MembershipStatus.ACTIVE,
    role_ids: tuple[uuid.UUID, ...] = (SEED_ROLE_TENANT_ADMIN_ID,),
    location_scope: dict[str, Any] | None = None,
) -> dict[str, Any]:
    clock = MutableClock(datetime(2026, 12, 30, 6, 0, 0, tzinfo=UTC))
    mono_now = [100.0]
    settings = make_dev_settings()
    pii_cipher = AesGcmCipher.from_base64_key(
        settings.pii_encryption_key.get_secret_value(),
        version=settings.pii_encryption_key_version,
    )
    admin_user_id = uuid.uuid4()
    membership_id = uuid.uuid4()
    password_plain = "StrongLabAdminPass!2026"
    mfa_secret_enc = (
        pii_cipher.encrypt(_TOTP_BASE32_KEY, associated_data=f"mfa:{admin_user_id}".encode("ascii"))
        if user_mfa_enrolled
        else None
    )

    repo = InMemoryAuthRepository(
        users=[
            UserRecord(
                user_id=admin_user_id,
                email="admin@example.com",
                display_name="Lab Admin",
                password_hash=hash_password(
                    password_plain, memory_cost=8192, iterations=1, lanes=1
                ),
                status=user_status,
                auth_version=1,
                mfa_enabled=user_mfa_enrolled,
                mfa_secret_enc=mfa_secret_enc,
            )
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
        ],
        memberships=[
            MembershipRecord(
                membership_id=membership_id,
                tenant_id=SEED_TENANT_ID,
                user_id=admin_user_id,
                role_ids=role_ids,
                location_scope=(
                    {"all": True, "location_ids": []} if location_scope is None else location_scope
                ),
                status=membership_status,
                auth_version=1,
            )
        ],
        tenant_statuses={SEED_TENANT_ID: TenantStatus.ACTIVE},
    )

    audit = _RecordingAuditWriter()
    auth_config = AuthConfig(
        session_ttl_seconds=3600,
        mfa_enabled=mfa_enabled,
        cookie_secure=cookie_secure,
        login_rate_limit_per_min=account_limit,
        login_ip_rate_limit_per_min=ip_limit,
        login_rate_limit_window_seconds=60.0,
    )
    limiter = LoginRateLimiter(
        account_limit=account_limit,
        ip_limit=ip_limit,
        window_seconds=60.0,
        clock=lambda: mono_now[0],
    )
    service = AuthService(
        repo,
        app_signing_key=TEST_APP_SECRET,
        csrf_signing_key=TEST_CSRF_SECRET,
        auth_config=auth_config,
        rate_limiter=limiter,
        pii_cipher=pii_cipher,
        audit_writer=audit,
        clock=clock,
    )

    app = create_app(settings, manage_db_lifecycle=False)
    app.state.auth_config = auth_config
    app.state.auth_service_provider = lambda: service

    # Probe endpoints to test RBAC + CSRF dependency factory directly
    @app.post("/api/v1/_probe/campaign")
    async def _probe_campaign(
        principal: Annotated[
            AdminPrincipal, Depends(require_permissions(AdminPermission.CAMPAIGN_MANAGE))
        ],
    ) -> dict[str, str]:
        return {"tenant_id": str(principal.tenant_id)}

    @app.get("/api/v1/_probe/audit")
    async def _probe_audit(
        principal: Annotated[
            AdminPrincipal, Depends(require_permissions(AdminPermission.AUDIT_VIEW))
        ],
    ) -> dict[str, str]:
        return {"tenant_id": str(principal.tenant_id)}

    @app.get("/api/v1/_probe/nms")
    async def _probe_nms(
        principal: Annotated[
            AdminPrincipal, Depends(require_permissions(AdminPermission.NMS_VIEW))
        ],
    ) -> dict[str, str]:
        return {"tenant_id": str(principal.tenant_id)}

    client = TestClient(app, base_url="https://admin.example.com", raise_server_exceptions=False)
    return {
        "app": app,
        "client": client,
        "repo": repo,
        "audit": audit,
        "clock": clock,
        "mono_now": mono_now,
        "user_id": admin_user_id,
        "membership_id": membership_id,
        "email": "admin@example.com",
        "password": password_plain,
    }


def _parse_set_cookie_headers(response: Any) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for header in response.headers.get_list("set-cookie"):
        name = header.split("=", 1)[0].strip()
        parsed[name] = header
    return parsed


def test_argon2id_hash_verify_and_fail_closed_bounds() -> None:
    encoded = hash_password("MyStrongPass!123", memory_cost=8192, iterations=1, lanes=1)
    assert encoded.startswith("$argon2id$v=19$")
    assert is_valid_argon2id_phc(encoded)
    assert verify_password("MyStrongPass!123", encoded) is True
    assert verify_password("WrongPass!123", encoded) is False
    assert verify_password("", encoded) is False

    # Tampered digest (mutate a data character, not the trailing char whose low 2 bits are padding)
    tampered = encoded[:-2] + ("A" if encoded[-2] != "A" else "B") + encoded[-1]
    assert verify_password("MyStrongPass!123", tampered) is False

    # Malformed & out-of-bounds memory cost (DoS protection)
    oversized_phc = (
        "$argon2id$v=19$m=99999999,t=3,p=1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAA"
    )
    assert not is_valid_argon2id_phc("$bcrypt$bad")
    assert not is_valid_argon2id_phc(oversized_phc)
    assert verify_password("anything", oversized_phc) is False

    # Session token tampering / expiration rejected
    assert verify_session_token("malformed", TEST_APP_SECRET) is None
    assert verify_session_token("a.b", TEST_APP_SECRET) is None


def test_non_dev_rejects_insecure_cookie_flag() -> None:
    non_dev = Settings(
        env=AppEnv.LAB,
        database_url=SecretStr(
            "postgresql+asyncpg://swm:strong-lab-db-pass-9876543210@db:5432/swm"
        ),
        app_secret_key=SecretStr("lab-app-secret-key-at-least-32-chars-long-01"),
        mac_hash_pepper=SecretStr("lab-mac-pepper-key-at-least-32-chars-long-02"),
        pii_encryption_key=SecretStr(base64.urlsafe_b64encode(b"D" * 32).decode("ascii")),
        allow_mock_adapter=False,
    )
    assert resolve_auth_config(non_dev, environ={}).cookie_secure is True
    assert resolve_auth_config(non_dev, environ={}).mfa_enabled is False
    with pytest.raises(ValueError, match="cannot be false"):
        resolve_auth_config(non_dev, environ={"SWM_ADMIN_COOKIE_SECURE": "false"})


def test_login_cookie_flags_host_only_and_me_profile() -> None:
    h = _build_auth_harness()
    client: TestClient = h["client"]

    # Client-supplied tenant_id in login body rejected by extra="forbid"
    spoof_login = client.post(
        "/api/v1/auth/login",
        json={
            "email": h["email"],
            "password": h["password"],
            "tenant_id": str(_OTHER_TENANT_ID),
        },
    )
    assert spoof_login.status_code == 400
    assert spoof_login.json()["error"]["code"] == "VALIDATION"

    res = client.post(
        "/api/v1/auth/login",
        json={"email": "  ADMIN@Example.com ", "password": h["password"]},
    )
    assert res.status_code == 200
    assert "no-store" in res.headers["cache-control"]
    body = res.json()
    assert body["tenant_id"] == str(SEED_TENANT_ID)
    assert body["email"] == "admin@example.com"
    assert body["mfa_required"] is False
    assert set(body["permissions"]) == {
        "nms.view",
        "nms.manage",
        "campaign.manage",
        "audit.view",
    }

    set_cookies = _parse_set_cookie_headers(res)
    session_hdr = set_cookies[ADMIN_SESSION_COOKIE_NAME]
    csrf_hdr = set_cookies[ADMIN_CSRF_COOKIE_NAME]
    assert "httponly" in session_hdr.lower()
    assert "secure" in session_hdr.lower()
    assert "samesite=strict" in session_hdr.lower()
    assert "path=/" in session_hdr.lower()
    assert "domain=" not in session_hdr.lower()

    assert "httponly" not in csrf_hdr.lower()
    assert "secure" in csrf_hdr.lower()
    assert "samesite=strict" in csrf_hdr.lower()
    assert "path=/" in csrf_hdr.lower()
    assert "domain=" not in csrf_hdr.lower()

    # GET /api/v1/auth/me works without CSRF header and ignores spoofed tenant_id
    me_res = client.get(
        "/api/v1/auth/me",
        params={"tenant_id": str(_OTHER_TENANT_ID)},
        headers={"X-Tenant-ID": str(_OTHER_TENANT_ID)},
    )
    assert me_res.status_code == 200
    assert me_res.json()["tenant_id"] == str(SEED_TENANT_ID)

    # Audit log contains SUCCESS with no raw password or cookie value
    assert any(
        e["action"] == "auth.login" and e["outcome"] == AuditOutcome.SUCCESS
        for e in h["audit"].events
    )
    audit_blob = str(h["audit"].events)
    assert h["password"] not in audit_blob
    assert client.cookies.get(ADMIN_SESSION_COOKIE_NAME) not in audit_blob


def test_csrf_double_submit_and_cross_session_rejection() -> None:
    h = _build_auth_harness()
    client: TestClient = h["client"]

    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": h["email"], "password": h["password"]},
    )
    assert login_res.status_code == 200
    session_val = client.cookies.get(ADMIN_SESSION_COOKIE_NAME)
    csrf_val = client.cookies.get(ADMIN_CSRF_COOKIE_NAME)
    assert session_val and csrf_val

    # Missing X-CSRF-Token -> 403 FORBIDDEN
    r_missing = client.post("/api/v1/_probe/campaign")
    assert r_missing.status_code == 403
    assert r_missing.json()["error"]["code"] == "FORBIDDEN"

    # Mismatched X-CSRF-Token -> 403 FORBIDDEN
    r_wrong = client.post(
        "/api/v1/_probe/campaign",
        headers={ADMIN_CSRF_HEADER_NAME: "wrong.token"},
    )
    assert r_wrong.status_code == 403
    assert r_wrong.json()["error"]["code"] == "FORBIDDEN"

    # Missing CSRF cookie even when header matches old value -> 403 FORBIDDEN
    no_csrf_client = TestClient(
        h["app"],
        base_url="https://admin.example.com",
        raise_server_exceptions=False,
    )
    no_csrf_client.cookies.set(ADMIN_SESSION_COOKIE_NAME, session_val)
    r_no_cookie = no_csrf_client.post(
        "/api/v1/_probe/campaign",
        headers={ADMIN_CSRF_HEADER_NAME: csrf_val},
    )
    assert r_no_cookie.status_code == 403

    # Verify CSRF from a different session is rejected
    assert (
        verify_admin_csrf_double_submit(
            cookie_value=csrf_val,
            header_value=csrf_val,
            session_jti="different-jti",
            user_id=h["user_id"],
            tenant_id=SEED_TENANT_ID,
            csrf_signing_key=TEST_CSRF_SECRET,
        )
        is False
    )

    # Matching session-bound double-submit succeeds
    r_ok = client.post("/api/v1/_probe/campaign", headers={ADMIN_CSRF_HEADER_NAME: csrf_val})
    assert r_ok.status_code == 200

    # Logout without CSRF rejected; with CSRF succeeds
    assert client.post("/api/v1/auth/logout").status_code == 403
    out_res = client.post("/api/v1/auth/logout", headers={ADMIN_CSRF_HEADER_NAME: csrf_val})
    assert out_res.status_code == 204
    cleared = _parse_set_cookie_headers(out_res)
    assert "max-age=0" in cleared[ADMIN_SESSION_COOKIE_NAME].lower()
    assert "max-age=0" in cleared[ADMIN_CSRF_COOKIE_NAME].lower()


def test_auth_version_immediate_revocation_and_status_enforcement() -> None:
    h = _build_auth_harness()
    client: TestClient = h["client"]

    client.post("/api/v1/auth/login", json={"email": h["email"], "password": h["password"]})
    old_session = client.cookies.get(ADMIN_SESSION_COOKIE_NAME)
    old_csrf = client.cookies.get(ADMIN_CSRF_COOKIE_NAME)
    assert old_session and old_csrf

    # Logout bumps membership auth_version -> replaying old session cookie returns 401
    logout_res = client.post(
        "/api/v1/auth/logout",
        headers={ADMIN_CSRF_HEADER_NAME: old_csrf},
    )
    assert logout_res.status_code == 204
    replay_client = TestClient(
        h["app"],
        base_url="https://admin.example.com",
        raise_server_exceptions=False,
    )
    replay_client.cookies.set(ADMIN_SESSION_COOKIE_NAME, old_session)
    replay_me = replay_client.get("/api/v1/auth/me")
    assert replay_me.status_code == 401
    assert replay_me.json()["error"]["code"] == "UNAUTHENTICATED"

    # Re-login and bump users.auth_version -> immediate revocation
    client.post("/api/v1/auth/login", json={"email": h["email"], "password": h["password"]})
    assert client.get("/api/v1/auth/me").status_code == 200
    user = h["repo"].users[h["user_id"]]
    h["repo"].users[h["user_id"]] = user.model_copy(update={"auth_version": user.auth_version + 1})
    assert client.get("/api/v1/auth/me").status_code == 401

    # Re-login, then suspend membership -> 403 FORBIDDEN
    client.post("/api/v1/auth/login", json={"email": h["email"], "password": h["password"]})
    assert client.get("/api/v1/auth/me").status_code == 200
    mem = h["repo"].memberships[h["membership_id"]]
    h["repo"].memberships[h["membership_id"]] = mem.model_copy(
        update={"status": MembershipStatus.SUSPENDED}
    )
    suspended_res = client.get("/api/v1/auth/me")
    assert suspended_res.status_code == 403
    assert suspended_res.json()["error"]["code"] == "FORBIDDEN"


def test_session_expiration_enforced() -> None:
    h = _build_auth_harness()
    client: TestClient = h["client"]
    client.post("/api/v1/auth/login", json={"email": h["email"], "password": h["password"]})
    assert client.get("/api/v1/auth/me").status_code == 200
    h["clock"].advance(seconds=3601)
    expired = client.get("/api/v1/auth/me")
    assert expired.status_code == 401


def test_anti_enumeration_and_login_rate_limiting() -> None:
    h = _build_auth_harness(account_limit=3, ip_limit=10)
    client: TestClient = h["client"]

    unknown = client.post(
        "/api/v1/auth/login",
        json={"email": "missing@example.com", "password": "wrong"},
    )
    wrong_pw = client.post(
        "/api/v1/auth/login",
        json={"email": h["email"], "password": "wrong"},
    )
    assert unknown.status_code == wrong_pw.status_code == 401
    assert unknown.json()["error"]["code"] == wrong_pw.json()["error"]["code"] == "UNAUTHENTICATED"
    assert (
        unknown.json()["error"]["message"]
        == wrong_pw.json()["error"]["message"]
        == "Invalid credentials."
    )

    # Disabled account yields identical response
    h_disabled = _build_auth_harness(user_status=UserStatus.DISABLED)
    dis_res = h_disabled["client"].post(
        "/api/v1/auth/login",
        json={"email": h_disabled["email"], "password": h_disabled["password"]},
    )
    assert dis_res.status_code == 401
    assert dis_res.json()["error"]["message"] == "Invalid credentials."

    # Account rate limit triggers on 4th attempt for same email + IP
    for _ in range(2):
        bad_attempt = client.post(
            "/api/v1/auth/login",
            json={"email": h["email"], "password": "wrong"},
        )
        assert bad_attempt.status_code == 401
    limited = client.post("/api/v1/auth/login", json={"email": h["email"], "password": "wrong"})
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMIT"
    assert int(limited.headers["retry-after"]) >= 1

    # Window slides forward -> allowed again
    h["mono_now"][0] += 61.0
    ok = client.post("/api/v1/auth/login", json={"email": h["email"], "password": h["password"]})
    assert ok.status_code == 200

    # Per-IP limit triggers across distinct emails
    h_ip = _build_auth_harness(account_limit=5, ip_limit=2)
    for addr in ("a@example.com", "b@example.com"):
        bad_ip = h_ip["client"].post(
            "/api/v1/auth/login",
            json={"email": addr, "password": "bad"},
        )
        assert bad_ip.status_code == 401
    ip_blocked = h_ip["client"].post(
        "/api/v1/auth/login",
        json={"email": "c@example.com", "password": "bad"},
    )
    assert ip_blocked.status_code == 429


def test_mfa_totp_feature_flag() -> None:
    # Flag ON + unenrolled user -> 403 FORBIDDEN
    h_unenrolled = _build_auth_harness(mfa_enabled=True, user_mfa_enrolled=False)
    r_unenrolled = h_unenrolled["client"].post(
        "/api/v1/auth/login",
        json={"email": h_unenrolled["email"], "password": h_unenrolled["password"]},
    )
    assert r_unenrolled.status_code == 403
    assert r_unenrolled.json()["error"]["code"] == "FORBIDDEN"

    # Flag ON + enrolled user
    h_mfa = _build_auth_harness(mfa_enabled=True, user_mfa_enrolled=True)
    client: TestClient = h_mfa["client"]
    now_ts = int(h_mfa["clock"]().timestamp())

    # Missing or wrong TOTP -> 401 UNAUTHENTICATED
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": h_mfa["email"], "password": h_mfa["password"]},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": h_mfa["email"], "password": h_mfa["password"], "totp_code": "000000"},
        ).status_code
        == 401
    )

    # Valid TOTP (previous window step allowed within +-1) -> 200 OK
    valid_code = generate_totp_code(_TOTP_BASE32_KEY, timestamp=now_ts - 30)
    ok = client.post(
        "/api/v1/auth/login",
        json={"email": h_mfa["email"], "password": h_mfa["password"], "totp_code": valid_code},
    )
    assert ok.status_code == 200
    assert ok.json()["mfa_required"] is True

    # Stale TOTP far outside +-1 step -> rejected
    stale_code = generate_totp_code(_TOTP_BASE32_KEY, timestamp=now_ts - 180)
    h_mfa["clock"].advance(seconds=1)
    assert stale_code != generate_totp_code(_TOTP_BASE32_KEY, timestamp=now_ts)
    h_mfa["clock"].now = h_mfa["clock"].now - timedelta(seconds=1)
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": h_mfa["email"], "password": h_mfa["password"], "totp_code": stale_code},
        ).status_code
        == 401
    )


def test_rbac_permissions_tenant_isolation_and_location_scope() -> None:
    # nms_operator can access nms.view/nms.manage, denied on campaign.manage/audit.view
    h = _build_auth_harness(
        role_ids=(SEED_ROLE_NMS_OPERATOR_ID,),
        location_scope={"all": False, "location_ids": [str(SEED_LOCATION_ID)]},
    )
    client: TestClient = h["client"]
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": h["email"], "password": h["password"]},
    )
    assert login_res.status_code == 200
    csrf_val = client.cookies.get(ADMIN_CSRF_COOKIE_NAME)
    assert csrf_val

    assert client.get("/api/v1/_probe/nms").status_code == 200
    assert client.get("/api/v1/_probe/audit").status_code == 403
    denied_campaign = client.post(
        "/api/v1/_probe/campaign",
        headers={ADMIN_CSRF_HEADER_NAME: csrf_val},
    )
    assert denied_campaign.status_code == 403

    # Tenant & location scope checks
    principal = AdminPrincipal(
        user_id=h["user_id"],
        email=h["email"],
        display_name="Op",
        tenant_id=SEED_TENANT_ID,
        membership_id=h["membership_id"],
        roles=("nms_operator",),
        permissions=frozenset({"nms.view", "nms.manage"}),
        location_scope=LocationScope.from_jsonb(
            {"all": False, "location_ids": [str(SEED_LOCATION_ID)]}
        ),
        user_auth_version=1,
        membership_auth_version=1,
        session_jti="jti-test",
    )
    principal.assert_tenant_access(SEED_TENANT_ID)
    with pytest.raises(ForbiddenError):
        principal.assert_tenant_access(_OTHER_TENANT_ID)

    # Direct location and descendant location (via ancestor_ids) allowed; outside denied
    principal.assert_location_access(SEED_LOCATION_ID)
    principal.assert_location_access(_CHILD_LOC_ID, ancestor_ids=(SEED_LOCATION_ID,))
    with pytest.raises(ForbiddenError):
        principal.assert_location_access(_OUTSIDE_LOC_ID)

    # Malformed location_scope JSONB fails closed
    bad_scope = LocationScope.from_jsonb({"all": False, "location_ids": ["not-a-uuid"]})
    assert bad_scope.all is False
    assert bad_scope.location_ids == ()
    assert bad_scope.allows_location(SEED_LOCATION_ID) is False
