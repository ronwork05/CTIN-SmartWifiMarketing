"""Unit tests for CP1-08 CMS module (CampaignResolver, SDD §4.3, INV-2, INV-5)."""

from __future__ import annotations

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
from sqlalchemy.exc import OperationalError

from swm.core.errors import FailClosedError
from swm.core.logging import configure_logging
from swm.db.enums import CampaignRevisionStatus, CampaignStatus, LocationType
from swm.db.seed import (
    SEED_ACTIVATED_AT,
    SEED_ALLOWED_GRANT_HOSTS,
    SEED_AP22_ID,
    SEED_DEFAULT_CAMPAIGN_ID,
    SEED_DEFAULT_REVISION_ID,
    SEED_LOCATION_ID,
    SEED_POLICY_CONFIG,
    SEED_PORTAL_FLOW_CONFIG,
    SEED_SCHEDULE_CONFIG,
    SEED_TARGET_SCOPE,
    SEED_TENANT_ID,
)
from swm.modules.cms import (
    CampaignCandidateRecord,
    CampaignResolutionError,
    CampaignResolver,
    CampaignTargetContext,
    DefaultCampaignMissingError,
    SqlAlchemyCampaignRepository,
    TargetScopeKind,
    UnsafeCampaignConfigError,
    load_iana_timezone,
    validate_campaign_safety,
)
from swm.modules.nms import ResolvedApContext

TENANT_A = SEED_TENANT_ID
TENANT_B = uuid.UUID("00000000-0000-4000-8000-000000000199")

LOC_SITE = SEED_LOCATION_ID
LOC_BUILDING = uuid.UUID("00000000-0000-4000-8000-000000000202")
LOC_FLOOR = uuid.UUID("00000000-0000-4000-8000-000000000203")
LOC_ZONE = uuid.UUID("00000000-0000-4000-8000-000000000204")
LOC_OTHER = uuid.UUID("00000000-0000-4000-8000-000000000299")

AP_ID = SEED_AP22_ID
AP_OTHER = uuid.UUID("00000000-0000-4000-8000-000000000399")


class InMemoryCampaignRepository:
    """In-memory CampaignRepository test double."""

    def __init__(
        self,
        candidates: Sequence[CampaignCandidateRecord] = (),
        *,
        error: Exception | None = None,
    ) -> None:
        self._candidates = list(candidates)
        self._error = error

    async def list_active_candidates(
        self, tenant_id: uuid.UUID
    ) -> Sequence[CampaignCandidateRecord]:
        if self._error is not None:
            raise self._error
        return list(self._candidates)


def _target(
    *,
    tenant_id: uuid.UUID = TENANT_A,
    ap_id: uuid.UUID = AP_ID,
    location_path: tuple[uuid.UUID, ...] = (LOC_SITE, LOC_BUILDING, LOC_FLOOR, LOC_ZONE),
    ap_groups: tuple[str, ...] = ("vip-lounge", "south-wing"),
    effective_timezone: str = "Asia/Ho_Chi_Minh",
) -> CampaignTargetContext:
    return CampaignTargetContext(
        tenant_id=tenant_id,
        ap_id=ap_id,
        location_id=location_path[-1],
        location_path=location_path,
        ap_groups=ap_groups,
        effective_timezone=effective_timezone,
    )


def _candidate(
    *,
    campaign_id: uuid.UUID | None = None,
    name: str = "Campaign",
    is_default: bool = False,
    priority: int = 10,
    activated_at: datetime | None = None,
    target_scope: dict[str, Any] | None = None,
    schedule_config: dict[str, Any] | None = None,
    portal_flow_config: dict[str, Any] | None = None,
    policy_config: dict[str, Any] | None = None,
    tenant_id: uuid.UUID = TENANT_A,
    campaign_status: CampaignStatus = CampaignStatus.ACTIVE,
    revision_status: CampaignRevisionStatus = CampaignRevisionStatus.PUBLISHED,
) -> CampaignCandidateRecord:
    cid = campaign_id or uuid.uuid4()
    return CampaignCandidateRecord(
        tenant_id=tenant_id,
        campaign_id=cid,
        campaign_name=name,
        is_default=is_default,
        campaign_status=campaign_status,
        revision_id=uuid.uuid4(),
        revision_no=1,
        revision_status=revision_status,
        priority=priority,
        activated_at=activated_at or datetime(2026, 12, 17, 1, 0, 0, tzinfo=UTC),
        portal_flow_config=dict(portal_flow_config or SEED_PORTAL_FLOW_CONFIG),
        policy_config=dict(policy_config or SEED_POLICY_CONFIG),
        schedule_config=dict(
            schedule_config or {"timezone": "Asia/Ho_Chi_Minh", "always_on": True}
        ),
        target_scope_json=dict(target_scope or {"scope": "ALL_TENANT"}),
    )


def _seed_default_candidate() -> CampaignCandidateRecord:
    return CampaignCandidateRecord(
        tenant_id=TENANT_A,
        campaign_id=SEED_DEFAULT_CAMPAIGN_ID,
        campaign_name="Default Campaign",
        is_default=True,
        campaign_status=CampaignStatus.ACTIVE,
        revision_id=SEED_DEFAULT_REVISION_ID,
        revision_no=1,
        revision_status=CampaignRevisionStatus.PUBLISHED,
        priority=0,
        activated_at=SEED_ACTIVATED_AT,
        portal_flow_config=dict(SEED_PORTAL_FLOW_CONFIG),
        policy_config=dict(SEED_POLICY_CONFIG),
        schedule_config=dict(SEED_SCHEDULE_CONFIG),
        target_scope_json=dict(SEED_TARGET_SCOPE),
    )


@pytest.mark.asyncio
async def test_priority_beats_specificity() -> None:
    now = datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    ap_specific_low_prio = _candidate(
        name="AP Low Prio",
        priority=10,
        target_scope={"scope": "AP", "ap_id": str(AP_ID)},
    )
    tenant_wide_high_prio = _candidate(
        name="Tenant High Prio",
        priority=50,
        target_scope={"scope": "ALL_TENANT"},
    )
    resolver = CampaignResolver(
        InMemoryCampaignRepository(
            [ap_specific_low_prio, tenant_wide_high_prio, _seed_default_candidate()]
        )
    )
    resolved = await resolver.resolve(_target(), ssid="CTIN-Lab-DemoBasic", now=now)
    assert resolved.campaign_id == tenant_wide_high_prio.campaign_id
    assert resolved.is_fallback is False


@pytest.mark.asyncio
async def test_specificity_hierarchy_ap_group_location_depth_all_tenant() -> None:
    now = datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    same_time = datetime(2026, 12, 17, 2, 0, 0, tzinfo=UTC)

    c_all = _candidate(
        name="All", priority=10, activated_at=same_time, target_scope={"scope": "ALL_TENANT"}
    )
    c_site = _candidate(
        name="Site",
        priority=10,
        activated_at=same_time,
        target_scope={"scope": "LOCATION", "location_id": str(LOC_SITE)},
    )
    c_floor = _candidate(
        name="Floor",
        priority=10,
        activated_at=same_time,
        target_scope={"scope": "LOCATION", "location_id": str(LOC_FLOOR)},
    )
    c_zone = _candidate(
        name="Zone",
        priority=10,
        activated_at=same_time,
        target_scope={"scope": "LOCATION", "location_id": str(LOC_ZONE)},
    )
    c_group = _candidate(
        name="Group",
        priority=10,
        activated_at=same_time,
        target_scope={"scope": "GROUP", "group": "vip-lounge"},
    )
    c_ap = _candidate(
        name="AP",
        priority=10,
        activated_at=same_time,
        target_scope={"scope": "AP", "ap_id": str(AP_ID)},
    )
    c_ap_ssid = _candidate(
        name="AP+SSID",
        priority=10,
        activated_at=same_time,
        target_scope={"scope": "AP", "ap_id": str(AP_ID), "ssid": "CTIN-Lab-DemoBasic"},
    )

    # Full chain: AP+SSID > AP > GROUP > Zone(depth 3) > Floor(depth 2) > Site(depth 0) > ALL_TENANT
    res = await CampaignResolver(
        InMemoryCampaignRepository([c_all, c_site, c_floor, c_zone, c_group, c_ap, c_ap_ssid])
    ).resolve(_target(), ssid="CTIN-Lab-DemoBasic", now=now)
    assert res.campaign_id == c_ap_ssid.campaign_id
    assert res.specificity.scope == TargetScopeKind.AP
    assert res.specificity.ssid_specific is True

    res = await CampaignResolver(
        InMemoryCampaignRepository([c_all, c_site, c_floor, c_zone, c_group, c_ap])
    ).resolve(_target(), ssid="CTIN-Lab-DemoBasic", now=now)
    assert res.campaign_id == c_ap.campaign_id

    res = await CampaignResolver(
        InMemoryCampaignRepository([c_all, c_site, c_floor, c_zone, c_group])
    ).resolve(_target(), ssid="CTIN-Lab-DemoBasic", now=now)
    assert res.campaign_id == c_group.campaign_id

    res = await CampaignResolver(
        InMemoryCampaignRepository([c_all, c_site, c_floor, c_zone])
    ).resolve(_target(), ssid="CTIN-Lab-DemoBasic", now=now)
    assert res.campaign_id == c_zone.campaign_id
    assert res.specificity.location_depth == 3

    res = await CampaignResolver(InMemoryCampaignRepository([c_all, c_site, c_floor])).resolve(
        _target(), ssid="CTIN-Lab-DemoBasic", now=now
    )
    assert res.campaign_id == c_floor.campaign_id
    assert res.specificity.location_depth == 2

    res = await CampaignResolver(InMemoryCampaignRepository([c_all, c_site])).resolve(
        _target(), ssid="CTIN-Lab-DemoBasic", now=now
    )
    assert res.campaign_id == c_site.campaign_id
    assert res.specificity.location_depth == 0


@pytest.mark.asyncio
async def test_activated_at_newer_wins_and_tie_breaks_by_campaign_id_with_warning() -> None:
    now = datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    older = _candidate(
        campaign_id=uuid.UUID("00000000-0000-4000-8000-000000000001"),
        name="Older",
        priority=10,
        activated_at=datetime(2026, 12, 17, 1, 0, 0, tzinfo=UTC),
    )
    newer = _candidate(
        campaign_id=uuid.UUID("00000000-0000-4000-8000-000000000002"),
        name="Newer",
        priority=10,
        activated_at=datetime(2026, 12, 17, 3, 0, 0, tzinfo=UTC),
    )
    future = _candidate(
        campaign_id=uuid.UUID("00000000-0000-4000-8000-000000000003"),
        name="Future",
        priority=99,
        activated_at=now + timedelta(minutes=1),
    )
    res_newer = await CampaignResolver(InMemoryCampaignRepository([older, newer, future])).resolve(
        _target(), now=now
    )
    assert res_newer.campaign_id == newer.campaign_id
    assert res_newer.tie_detected is False

    # Exact tie on priority, specificity, and activated_at -> lowest campaign_id wins + warning log
    stream = io.StringIO()
    configure_logging(level="INFO", service_name="swm-test", stream=stream)
    try:
        tie_time = datetime(2026, 12, 17, 4, 0, 0, tzinfo=UTC)
        id_low = uuid.UUID("00000000-0000-4000-8000-000000000010")
        id_high = uuid.UUID("00000000-0000-4000-8000-000000000020")
        c_high = _candidate(
            campaign_id=id_high, name="Tie High", priority=20, activated_at=tie_time
        )
        c_low = _candidate(campaign_id=id_low, name="Tie Low", priority=20, activated_at=tie_time)

        # Reverse input order to prove order-independence
        res_tie = await CampaignResolver(InMemoryCampaignRepository([c_high, c_low])).resolve(
            _target(), now=now
        )
        assert res_tie.campaign_id == id_low
        assert res_tie.tie_detected is True
        assert res_tie.tied_campaign_ids == (id_low, id_high)

        log_line = stream.getvalue().strip()
        assert log_line
        log_record = json.loads(log_line)
        assert log_record["level"] == "WARNING"
        assert "tie" in log_record["message"].lower()
        assert log_record["extra"]["winner_campaign_id"] == str(id_low)
    finally:
        logging.getLogger("swm").handlers.clear()


@pytest.mark.asyncio
async def test_schedule_windows_in_iana_timezone_and_utc_bounds() -> None:
    # 2026-12-17 is Thursday. 10:00+07:00 == 03:00Z
    now_inside = datetime(2026, 12, 17, 3, 0, 0, tzinfo=UTC)
    now_outside = datetime(2026, 12, 17, 13, 0, 0, tzinfo=UTC)  # 20:00+07:00

    scheduled = _candidate(
        name="Lunch Promo",
        priority=30,
        schedule_config={
            "timezone": "Asia/Ho_Chi_Minh",
            "start_at": "2026-12-17T00:00:00Z",
            "end_at": "2026-12-18T00:00:00Z",
            "windows": [{"days": ["thu"], "start_time": "09:00", "end_time": "14:00"}],
        },
    )
    resolver = CampaignResolver(InMemoryCampaignRepository([scheduled, _seed_default_candidate()]))

    res_in = await resolver.resolve(_target(), now=now_inside)
    assert res_in.campaign_id == scheduled.campaign_id
    assert res_in.is_fallback is False

    res_out = await resolver.resolve(_target(), now=now_outside)
    assert res_out.campaign_id == SEED_DEFAULT_CAMPAIGN_ID
    assert res_out.is_fallback is True


@pytest.mark.asyncio
async def test_non_active_and_other_tenant_candidates_are_ignored() -> None:
    now = datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    paused = _candidate(name="Paused", priority=90, campaign_status=CampaignStatus.PAUSED)
    draft_rev = _candidate(
        name="DraftRev", priority=90, revision_status=CampaignRevisionStatus.DRAFT
    )
    other_tenant = _candidate(name="OtherTenant", priority=90, tenant_id=TENANT_B)
    other_ap = _candidate(
        name="OtherAP", priority=90, target_scope={"scope": "AP", "ap_id": str(AP_OTHER)}
    )
    other_loc = _candidate(
        name="OtherLoc",
        priority=90,
        target_scope={"scope": "LOCATION", "location_id": str(LOC_OTHER)},
    )
    other_ssid = _candidate(
        name="OtherSSID", priority=90, target_scope={"scope": "ALL_TENANT", "ssid": "Other-SSID"}
    )

    resolver = CampaignResolver(
        InMemoryCampaignRepository(
            [
                paused,
                draft_rev,
                other_tenant,
                other_ap,
                other_loc,
                other_ssid,
                _seed_default_candidate(),
            ]
        )
    )
    resolved = await resolver.resolve(_target(), ssid="CTIN-Lab-DemoBasic", now=now)
    assert resolved.campaign_id == SEED_DEFAULT_CAMPAIGN_ID
    assert resolved.is_fallback is True


@pytest.mark.asyncio
async def test_missing_inactive_or_duplicate_default_campaign_fails_closed() -> None:
    now = datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)

    # Missing default
    with pytest.raises(DefaultCampaignMissingError):
        await CampaignResolver(InMemoryCampaignRepository([])).resolve(_target(), now=now)

    # Inactive default schedule
    inactive_default = _candidate(
        name="Default",
        is_default=True,
        priority=0,
        schedule_config={"timezone": "Etc/UTC", "always_on": False},
    )
    with pytest.raises(DefaultCampaignMissingError):
        await CampaignResolver(InMemoryCampaignRepository([inactive_default])).resolve(
            _target(), now=now
        )

    # Duplicate active defaults
    d1 = _seed_default_candidate()
    d2 = _candidate(name="Second Default", is_default=True, priority=0)
    with pytest.raises(UnsafeCampaignConfigError):
        await CampaignResolver(InMemoryCampaignRepository([d1, d2])).resolve(_target(), now=now)

    # Naive now rejected
    with pytest.raises(CampaignResolutionError):
        await CampaignResolver(InMemoryCampaignRepository([d1])).resolve(
            _target(), now=datetime(2026, 12, 17, 8, 0, 0)
        )


@pytest.mark.parametrize(
    ("flow_override", "policy_override"),
    [
        ({"schema_version": "2.0"}, {}),
        ({"flow_type": "unknown_flow"}, {}),
        ({"steps": [{"id": "s1", "type": "text", "text": "no button"}]}, {}),
        (
            {
                "steps": [
                    {"id": "s1", "type": "form", "fields": []},
                    {"id": "s2", "type": "button_connect", "label": "Go"},
                ]
            },
            {},
        ),
        (
            {
                "steps": [
                    {
                        "id": "s1",
                        "type": "consent",
                        "purpose": "MARKETING",
                        "doc_version_ref": "doc-terms-v1",
                        "default_checked": True,
                    },
                    {"id": "s2", "type": "button_connect", "label": "Go"},
                ]
            },
            {},
        ),
        (
            {
                "steps": [
                    {
                        "id": "s1",
                        "type": "consent",
                        "purpose": "MARKETING",
                        "doc_version_ref": "doc-terms-v1",
                        "required": True,
                    },
                    {"id": "s2", "type": "button_connect", "label": "Go"},
                ]
            },
            {},
        ),
        (
            {
                "steps": [
                    {"id": "s1", "type": "consent", "purpose": "ACCESS_TERMS"},
                    {"id": "s2", "type": "button_connect", "label": "Go"},
                ]
            },
            {},
        ),
        (
            {
                "steps": [
                    {
                        "id": "s1",
                        "type": "consent",
                        "purpose": "ACCESS_TERMS",
                        "doc_version_ref": "missing-doc-ref",
                    },
                    {"id": "s2", "type": "button_connect", "label": "Go"},
                ]
            },
            {},
        ),
        (
            {
                "steps": [
                    {"id": "s1", "type": "text", "text": "<script>alert(1)</script>"},
                    {"id": "s2", "type": "button_connect", "label": "Go"},
                ]
            },
            {},
        ),
        ({"redirect_after_connect": "http://example.com/landing"}, {}),
        ({}, {"session_timeout_s": 0}),
        ({}, {"attempt_token_ttl_s": True}),
    ],
)
def test_validate_campaign_safety_rejects_unsafe_configs(
    flow_override: dict[str, Any], policy_override: dict[str, Any]
) -> None:
    flow = dict(SEED_PORTAL_FLOW_CONFIG)
    flow.update(flow_override)
    policy = dict(SEED_POLICY_CONFIG)
    policy.update(policy_override)
    with pytest.raises(UnsafeCampaignConfigError):
        validate_campaign_safety(flow, policy, allowed_redirect_hosts=["example.com"])


def test_load_iana_timezone_rejects_unknown_zone() -> None:
    assert load_iana_timezone("Asia/Ho_Chi_Minh") is not None
    assert load_iana_timezone("Etc/UTC") is not None
    with pytest.raises(UnsafeCampaignConfigError):
        load_iana_timezone("Mars/Olympus_Mons")


@pytest.mark.asyncio
async def test_resolved_ap_context_from_nms_works_directly_with_cms_resolver() -> None:
    ap_ctx = ResolvedApContext(
        tenant_id=TENANT_A,
        tenant_code="ctin-lab-tenant",
        tenant_timezone="Asia/Ho_Chi_Minh",
        tenant_locale="vi-VN",
        location_id=LOC_SITE,
        location_code="ctin-lab-site-01",
        location_type=LocationType.SITE,
        location_timezone="Asia/Ho_Chi_Minh",
        location_path=(LOC_SITE,),
        ap_id=AP_ID,
        ap_identifier="ctin-lab-ap22-01",
        vendor_code="hpe_instant_on",
        allowed_grant_hosts=tuple(SEED_ALLOWED_GRANT_HOSTS),
        resolved_ssid="CTIN-Lab-DemoBasic",
    )
    resolved = await CampaignResolver(
        InMemoryCampaignRepository([_seed_default_candidate()])
    ).resolve(ap_ctx, ssid=ap_ctx.resolved_ssid, now=datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC))
    assert resolved.campaign_id == SEED_DEFAULT_CAMPAIGN_ID
    assert resolved.is_fallback is True


@pytest.mark.asyncio
async def test_sqlalchemy_campaign_repository_query_and_fail_closed() -> None:
    stmt = SqlAlchemyCampaignRepository.build_active_candidates_query(TENANT_A)
    compiled = str(stmt.compile())
    assert "campaigns" in compiled
    assert "campaign_revisions" in compiled
    assert "active_revision_id" in compiled

    mock_session = AsyncMock()
    mock_session.execute.side_effect = OperationalError("SELECT 1", {}, Exception("conn lost"))
    repo = SqlAlchemyCampaignRepository(mock_session)
    with pytest.raises(FailClosedError):
        await repo.list_active_candidates(TENANT_A)


def test_cms_is_completely_vendor_agnostic() -> None:
    cms_dir = Path(__file__).resolve().parents[2] / "backend" / "src" / "swm" / "modules" / "cms"
    for py_file in cms_dir.glob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        assert "vendor" not in content.lower(), f"Vendor reference found in {py_file}"


@pytest.mark.asyncio
async def test_malformed_unrelated_regular_campaign_is_isolated_and_logged() -> None:
    now = datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    stream = io.StringIO()
    configure_logging(level="INFO", service_name="swm-test", stream=stream)
    try:
        bad_scope = _candidate(
            name="BadScope", priority=99, target_scope={"scope": "UNKNOWN_SCOPE"}
        )
        bad_schedule = _candidate(
            name="BadSchedule",
            priority=98,
            schedule_config={"timezone": "Mars/Olympus_Mons"},
        )
        bad_naive_ts = _candidate(
            name="BadNaive",
            priority=97,
            activated_at=datetime(2026, 12, 17, 1, 0, 0),
        )
        valid_campaign = _candidate(name="ValidCampaign", priority=10)

        resolved = await CampaignResolver(
            InMemoryCampaignRepository(
                [bad_scope, bad_schedule, bad_naive_ts, valid_campaign, _seed_default_candidate()]
            )
        ).resolve(_target(), now=now)

        assert resolved.campaign_id == valid_campaign.campaign_id
        assert resolved.is_fallback is False
        logs = [json.loads(line) for line in stream.getvalue().strip().splitlines() if line.strip()]
        assert len(logs) == 3
        assert all(entry["level"] == "ERROR" for entry in logs)

        # Winning regular campaign with unsafe flow config still fails closed.
        unsafe_winner = _candidate(
            name="UnsafeWinner",
            priority=50,
            portal_flow_config={
                **SEED_PORTAL_FLOW_CONFIG,
                "redirect_after_connect": "http://bad.test",
            },
        )
        with pytest.raises(UnsafeCampaignConfigError):
            await CampaignResolver(
                InMemoryCampaignRepository([unsafe_winner, _seed_default_candidate()])
            ).resolve(_target(), now=now)

        # Malformed Default Campaign still fails closed.
        bad_default = _candidate(
            name="BadDefault",
            is_default=True,
            priority=0,
            schedule_config={"timezone": "Mars/Olympus_Mons"},
        )
        with pytest.raises(UnsafeCampaignConfigError):
            await CampaignResolver(InMemoryCampaignRepository([bad_default])).resolve(
                _target(), now=now
            )
    finally:
        logging.getLogger("swm").handlers.clear()


@pytest.mark.asyncio
async def test_per_call_redirect_allowlist_and_require_allowlist_guard() -> None:
    now = datetime(2026, 12, 17, 8, 0, 0, tzinfo=UTC)
    resolver = CampaignResolver(InMemoryCampaignRepository([_seed_default_candidate()]))

    ok = await resolver.resolve(_target(), now=now, allowed_redirect_hosts=["example.com"])
    assert ok.campaign_id == SEED_DEFAULT_CAMPAIGN_ID

    with pytest.raises(UnsafeCampaignConfigError):
        await resolver.resolve(_target(), now=now, allowed_redirect_hosts=["other.example.test"])

    strict_resolver = CampaignResolver(
        InMemoryCampaignRepository([_seed_default_candidate()]),
        require_redirect_allowlist=True,
    )
    with pytest.raises(UnsafeCampaignConfigError):
        await strict_resolver.resolve(_target(), now=now)
