# ruff: noqa: S608  (seed SQL is built only from module constants, never from user input)
"""Synthetic CP1 seed data (1 Tenant, 1 Location, 1 AP22, 1 Default Campaign + revision).

All values are fictitious lab placeholders: no real MAC/IP/VLAN/PII/secret (Planning/README §4.2).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from swm.db.models import AccessPoint, Campaign, CampaignRevision, Location, Tenant

SEED_TENANT_ID = uuid.UUID("00000000-0000-4000-8000-000000000101")
SEED_LOCATION_ID = uuid.UUID("00000000-0000-4000-8000-000000000201")
SEED_AP22_ID = uuid.UUID("00000000-0000-4000-8000-000000000301")
SEED_DEFAULT_CAMPAIGN_ID = uuid.UUID("00000000-0000-4000-8000-000000000401")
SEED_DEFAULT_REVISION_ID = uuid.UUID("00000000-0000-4000-8000-000000000501")

SEED_TENANT_CODE = "ctin-lab-tenant"
SEED_LOCATION_CODE = "ctin-lab-site-01"
SEED_AP_VENDOR_CODE = "hpe_instant_on"
SEED_AP_IDENTIFIER = "ctin-lab-ap22-01"
SEED_ACTIVATED_AT = datetime(2026, 12, 17, 0, 0, 0, tzinfo=UTC)

SEED_AP22_CAPABILITY_PROFILE: dict[str, Any] = {
    "vendor_code": SEED_AP_VENDOR_CODE,
    "tier1": {
        "capabilities": "SUPPORTED",
        "parse_entry_request": "SUPPORTED",
        "validate_grant_target": "SUPPORTED",
        "build_grant_action": "SUPPORTED",
        "build_decline_action": "SUPPORTED",
        "extract_reconciliation_keys": "SUPPORTED",
        "radius_auth": "SUPPORTED",
        "radius_accounting": "SUPPORTED",
    },
    "tier2": {
        "discover": "UNSUPPORTED",
        "provision": "UNSUPPORTED",
        "readback": "UNSUPPORTED",
        "disconnect_session": "UNSUPPORTED",
        "apply_policy": "UNSUPPORTED",
        "fetch_telemetry": "UNKNOWN",
    },
    "grant_methods": ["HTML_FORM_POST", "RADIUS_AUTH"],
}

SEED_PORTAL_FLOW_CONFIG: dict[str, Any] = {
    "schema_version": "1.0",
    "flow_type": "ads_clickthrough",
    "locale": "vi-VN",
    "documents": {
        "doc-terms-v1": {
            "purpose": "ACCESS_TERMS",
            "locale": "vi-VN",
            "version": "1",
            "text": "Dieu khoan su dung WiFi (noi dung gia lap cho Lab).",
        }
    },
    "steps": [
        {"id": "s1", "type": "text", "text": "Chao mung ban den voi CTIN Lab WiFi (demo)."},
        {
            "id": "s2",
            "type": "consent",
            "purpose": "ACCESS_TERMS",
            "doc_version_ref": "doc-terms-v1",
            "required": True,
            "mode": "implicit_on_connect",
        },
        {"id": "s3", "type": "button_connect", "label": "Ket noi WiFi"},
    ],
    "redirect_after_connect": "https://example.com/demo-landing",
}

SEED_POLICY_CONFIG: dict[str, Any] = {
    "attempt_token_ttl_s": 300,
    "grant_window_s": 120,
    "session_timeout_s": 900,
    "idle_timeout_s": 300,
}
SEED_SCHEDULE_CONFIG: dict[str, Any] = {"timezone": "Asia/Ho_Chi_Minh", "always_on": True}
SEED_TARGET_SCOPE: dict[str, Any] = {"scope": "ALL_TENANT"}
SEED_SSID_MAP: dict[str, Any] = {
    "#CTIN-Lab-DemoBasic": "basic",
    "#CTIN-Lab-DemoAdvanced": "advanced",
}
SEED_ALLOWED_GRANT_HOSTS: list[str] = ["captive-2022.aio.cloudauth.net"]
SEED_AP_MAC_HASH = "v1:0000000000000000000000000000000000000000000000000000000000000001"


def _q(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _j(value: Any) -> str:
    return _q(json.dumps(value, sort_keys=True, ensure_ascii=True)) + "::jsonb"


def seed_sql_statements() -> list[str]:
    """Literal-SQL seed statements (valid for both online and offline ``--sql`` migrations)."""
    return [
        "INSERT INTO tenants (tenant_id, tenant_code, name, status, timezone, locale, "
        "mac_hash_key_ref) VALUES ("
        f"{_q(str(SEED_TENANT_ID))}, {_q(SEED_TENANT_CODE)}, 'CTIN Lab Tenant (synthetic)', "
        "'ACTIVE', 'Asia/Ho_Chi_Minh', 'vi-VN', 'env:SWM_MAC_HASH_PEPPER:v1') "
        "ON CONFLICT DO NOTHING",
        "INSERT INTO locations (location_id, tenant_id, location_code, name, type, city_code, "
        "region_code, status) VALUES ("
        f"{_q(str(SEED_LOCATION_ID))}, {_q(str(SEED_TENANT_ID))}, {_q(SEED_LOCATION_CODE)}, "
        "'CTIN Lab Site 01 (synthetic)', 'SITE', 'VN-HN', 'VN-NORTH', 'ACTIVE') "
        "ON CONFLICT DO NOTHING",
        "INSERT INTO access_points (ap_id, tenant_id, location_id, vendor_code, model_code, "
        "ap_identifier, ap_mac_hash, ssid_map, capability_profile_json, "
        "allowed_grant_hosts_json, adapter_version, health_state, status) VALUES ("
        f"{_q(str(SEED_AP22_ID))}, {_q(str(SEED_TENANT_ID))}, {_q(str(SEED_LOCATION_ID))}, "
        f"{_q(SEED_AP_VENDOR_CODE)}, 'AP22-RW', {_q(SEED_AP_IDENTIFIER)}, {_q(SEED_AP_MAC_HASH)}, "
        f"{_j(SEED_SSID_MAP)}, {_j(SEED_AP22_CAPABILITY_PROFILE)}, "
        f"{_j(SEED_ALLOWED_GRANT_HOSTS)}, '0.1.0', 'UNKNOWN', 'ACTIVE') ON CONFLICT DO NOTHING",
        "INSERT INTO campaigns (campaign_id, tenant_id, name, is_default, status, "
        "kpi_target_json) VALUES ("
        f"{_q(str(SEED_DEFAULT_CAMPAIGN_ID))}, {_q(str(SEED_TENANT_ID))}, "
        "'Default Campaign', true, 'ACTIVE', '{}'::jsonb) ON CONFLICT DO NOTHING",
        "INSERT INTO campaign_revisions (revision_id, tenant_id, campaign_id, revision_no, "
        "portal_flow_config, policy_config, schedule_config, target_scope_json, priority, "
        "activated_at, status) VALUES ("
        f"{_q(str(SEED_DEFAULT_REVISION_ID))}, {_q(str(SEED_TENANT_ID))}, "
        f"{_q(str(SEED_DEFAULT_CAMPAIGN_ID))}, 1, {_j(SEED_PORTAL_FLOW_CONFIG)}, "
        f"{_j(SEED_POLICY_CONFIG)}, {_j(SEED_SCHEDULE_CONFIG)}, {_j(SEED_TARGET_SCOPE)}, 0, "
        f"{_q(SEED_ACTIVATED_AT.isoformat())}::timestamptz, 'PUBLISHED') ON CONFLICT DO NOTHING",
        f"UPDATE campaigns SET active_revision_id = {_q(str(SEED_DEFAULT_REVISION_ID))} "
        f"WHERE campaign_id = {_q(str(SEED_DEFAULT_CAMPAIGN_ID))} AND active_revision_id IS NULL",
    ]


async def seed_cp1_foundation(session: AsyncSession) -> None:
    """Idempotently insert the CP1 synthetic seed (does not commit)."""
    await session.execute(
        pg_insert(Tenant)
        .values(
            tenant_id=SEED_TENANT_ID,
            tenant_code=SEED_TENANT_CODE,
            name="CTIN Lab Tenant (synthetic)",
            status="ACTIVE",
            timezone="Asia/Ho_Chi_Minh",
            locale="vi-VN",
            mac_hash_key_ref="env:SWM_MAC_HASH_PEPPER:v1",
        )
        .on_conflict_do_nothing()
    )
    await session.execute(
        pg_insert(Location)
        .values(
            location_id=SEED_LOCATION_ID,
            tenant_id=SEED_TENANT_ID,
            location_code=SEED_LOCATION_CODE,
            name="CTIN Lab Site 01 (synthetic)",
            type="SITE",
            city_code="VN-HN",
            region_code="VN-NORTH",
            status="ACTIVE",
        )
        .on_conflict_do_nothing()
    )
    await session.execute(
        pg_insert(AccessPoint)
        .values(
            ap_id=SEED_AP22_ID,
            tenant_id=SEED_TENANT_ID,
            location_id=SEED_LOCATION_ID,
            vendor_code=SEED_AP_VENDOR_CODE,
            model_code="AP22-RW",
            ap_identifier=SEED_AP_IDENTIFIER,
            ap_mac_hash=SEED_AP_MAC_HASH,
            ssid_map=SEED_SSID_MAP,
            capability_profile_json=SEED_AP22_CAPABILITY_PROFILE,
            allowed_grant_hosts_json=SEED_ALLOWED_GRANT_HOSTS,
            adapter_version="0.1.0",
            health_state="UNKNOWN",
            status="ACTIVE",
        )
        .on_conflict_do_nothing()
    )
    await session.execute(
        pg_insert(Campaign)
        .values(
            campaign_id=SEED_DEFAULT_CAMPAIGN_ID,
            tenant_id=SEED_TENANT_ID,
            name="Default Campaign",
            is_default=True,
            status="ACTIVE",
            kpi_target_json={},
        )
        .on_conflict_do_nothing()
    )
    await session.execute(
        pg_insert(CampaignRevision)
        .values(
            revision_id=SEED_DEFAULT_REVISION_ID,
            tenant_id=SEED_TENANT_ID,
            campaign_id=SEED_DEFAULT_CAMPAIGN_ID,
            revision_no=1,
            portal_flow_config=SEED_PORTAL_FLOW_CONFIG,
            policy_config=SEED_POLICY_CONFIG,
            schedule_config=SEED_SCHEDULE_CONFIG,
            target_scope_json=SEED_TARGET_SCOPE,
            priority=0,
            activated_at=SEED_ACTIVATED_AT,
            status="PUBLISHED",
        )
        .on_conflict_do_nothing()
    )
    current = await session.scalar(
        select(Campaign.active_revision_id).where(Campaign.campaign_id == SEED_DEFAULT_CAMPAIGN_ID)
    )
    if current is None:
        await session.execute(
            update(Campaign)
            .where(Campaign.campaign_id == SEED_DEFAULT_CAMPAIGN_ID)
            .values(active_revision_id=SEED_DEFAULT_REVISION_ID)
        )
