"""Deterministic CampaignResolver and safety/schedule validators (SDD §3.2, §4.3; INV-2, INV-5)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import UTC, datetime, time, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from pydantic import HttpUrl, TypeAdapter, ValidationError

from swm.core.errors import SwmError
from swm.core.time import ensure_utc, parse_iso_utc, utc_now
from swm.db.enums import CampaignRevisionStatus, CampaignStatus
from swm.modules.cms.errors import (
    CampaignResolutionError,
    DefaultCampaignMissingError,
    UnsafeCampaignConfigError,
)
from swm.modules.cms.models import (
    TARGET_SCOPE_RANKS,
    CampaignCandidateRecord,
    CampaignTargetApProtocol,
    CampaignTargetContext,
    ResolvedCampaign,
    TargetScopeKind,
    TargetSpecificity,
)
from swm.modules.cms.repository import CampaignRepository

logger = logging.getLogger("swm.modules.cms")

_HTTP_URL_ADAPTER: TypeAdapter[HttpUrl] = TypeAdapter(HttpUrl)

_ALLOWED_FLOW_TYPES = frozenset(
    {"ads_clickthrough", "lead_form", "video_gate", "survey", "event_checkin", "agenda"}
)
_ALLOWED_STEP_TYPES = frozenset(
    {"media", "text", "form", "consent", "timer_gate", "survey", "button_connect"}
)
_POLICY_POSITIVE_INT_KEYS = (
    "attempt_token_ttl_s",
    "grant_window_s",
    "session_timeout_s",
    "idle_timeout_s",
)
_DAY_NAME_MAP: dict[str, int] = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}

# Fixed-offset fallback when the host lacks tzdata (e.g. minimal Windows venv).
_FIXED_OFFSET_ZONES: dict[str, tzinfo] = {
    "UTC": UTC,
    "Etc/UTC": UTC,
    "Etc/GMT": UTC,
    "Asia/Ho_Chi_Minh": timezone(timedelta(hours=7), name="Asia/Ho_Chi_Minh"),
    "Asia/Saigon": timezone(timedelta(hours=7), name="Asia/Saigon"),
    "Asia/Bangkok": timezone(timedelta(hours=7), name="Asia/Bangkok"),
    "Asia/Jakarta": timezone(timedelta(hours=7), name="Asia/Jakarta"),
    "Asia/Singapore": timezone(timedelta(hours=8), name="Asia/Singapore"),
    "Asia/Shanghai": timezone(timedelta(hours=8), name="Asia/Shanghai"),
    "Asia/Tokyo": timezone(timedelta(hours=9), name="Asia/Tokyo"),
    "Asia/Seoul": timezone(timedelta(hours=9), name="Asia/Seoul"),
    "Asia/Kolkata": timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata"),
}


def load_iana_timezone(tz_name: str) -> tzinfo:
    """Load an IANA timezone, falling back to known fixed-offset zones if tzdata is absent."""
    stripped = (tz_name or "").strip()
    if not stripped:
        raise UnsafeCampaignConfigError("IANA timezone name must not be empty.")
    try:
        return ZoneInfo(stripped)
    except ZoneInfoNotFoundError as exc:
        has_tzdata = bool(available_timezones())
        if (not has_tzdata or stripped in {"UTC", "Etc/UTC"}) and stripped in _FIXED_OFFSET_ZONES:
            return _FIXED_OFFSET_ZONES[stripped]
        raise UnsafeCampaignConfigError(f"Invalid or unknown IANA timezone: {stripped!r}.") from exc


def _parse_hhmm(raw: Any, *, allow_2400: bool = False) -> tuple[time, bool]:
    if not isinstance(raw, str):
        raise UnsafeCampaignConfigError("Schedule window time must be an HH:MM string.")
    value = raw.strip()
    if value == "24:00":
        if not allow_2400:
            raise UnsafeCampaignConfigError("Schedule start_time cannot be '24:00'.")
        return time(23, 59, 59, 999999), True
    parts = value.split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise UnsafeCampaignConfigError("Schedule time must be formatted as HH:MM.")
    hour = int(parts[0])
    minute = int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise UnsafeCampaignConfigError("Schedule time hour/minute out of range.")
    return time(hour, minute), False


def _parse_days(raw_days: Any) -> set[int]:
    if not isinstance(raw_days, list | tuple) or not raw_days:
        raise UnsafeCampaignConfigError("Schedule window 'days' must be a non-empty list.")
    result: set[int] = set()
    for item in raw_days:
        if isinstance(item, int) and not isinstance(item, bool) and 0 <= item <= 6:
            result.add(item)
        elif isinstance(item, str) and item.strip().lower() in _DAY_NAME_MAP:
            result.add(_DAY_NAME_MAP[item.strip().lower()])
        else:
            raise UnsafeCampaignConfigError("Invalid weekday value in schedule window.")
    return result


def is_schedule_active(
    schedule_config: Mapping[str, Any],
    now_utc: datetime,
    fallback_timezone: str = "Etc/UTC",
) -> bool:
    """Evaluate schedule_config at ``now_utc`` using its IANA timezone (SDD §4.3)."""
    if not isinstance(schedule_config, Mapping):
        raise UnsafeCampaignConfigError("schedule_config must be an object.")

    tz_raw = schedule_config.get("timezone")
    if tz_raw is None:
        tz_name = fallback_timezone or "Etc/UTC"
    elif isinstance(tz_raw, str):
        tz_name = tz_raw
    else:
        raise UnsafeCampaignConfigError("schedule_config.timezone must be a string.")
    tz = load_iana_timezone(tz_name)

    start_at_raw = schedule_config.get("start_at")
    end_at_raw = schedule_config.get("end_at")
    start_dt: datetime | None = None
    end_dt: datetime | None = None

    if start_at_raw is not None:
        if not isinstance(start_at_raw, str):
            raise UnsafeCampaignConfigError("schedule_config.start_at must be an ISO-8601 string.")
        try:
            start_dt = parse_iso_utc(start_at_raw)
        except ValueError as exc:
            raise UnsafeCampaignConfigError("Invalid schedule_config.start_at timestamp.") from exc

    if end_at_raw is not None:
        if not isinstance(end_at_raw, str):
            raise UnsafeCampaignConfigError("schedule_config.end_at must be an ISO-8601 string.")
        try:
            end_dt = parse_iso_utc(end_at_raw)
        except ValueError as exc:
            raise UnsafeCampaignConfigError("Invalid schedule_config.end_at timestamp.") from exc

    if start_dt is not None and end_dt is not None and end_dt <= start_dt:
        raise UnsafeCampaignConfigError("schedule_config.end_at must be strictly after start_at.")

    if start_dt is not None and now_utc < start_dt:
        return False
    if end_dt is not None and now_utc >= end_dt:
        return False

    always_on = schedule_config.get("always_on")
    if always_on is not None and not isinstance(always_on, bool):
        raise UnsafeCampaignConfigError("schedule_config.always_on must be a boolean.")

    windows = schedule_config.get("windows")
    if windows is None:
        return always_on is not False

    if not isinstance(windows, list):
        raise UnsafeCampaignConfigError("schedule_config.windows must be a list.")
    if not windows:
        return False

    local_now = now_utc.astimezone(tz)
    local_weekday = local_now.weekday()
    local_time = local_now.time()

    for window in windows:
        if not isinstance(window, Mapping):
            raise UnsafeCampaignConfigError("Each schedule window must be an object.")
        if "days" in window and window["days"] is not None:
            allowed_days = _parse_days(window["days"])
            if local_weekday not in allowed_days:
                continue

        start_t, _ = _parse_hhmm(window.get("start_time", "00:00"), allow_2400=False)
        end_t, end_is_2400 = _parse_hhmm(window.get("end_time", "24:00"), allow_2400=True)
        if not end_is_2400 and end_t <= start_t:
            raise UnsafeCampaignConfigError("Schedule window end_time must be after start_time.")

        if start_t <= local_time and (end_is_2400 or local_time < end_t):
            return True

    return False


def _extract_uuid_targets(
    scope_cfg: Mapping[str, Any], singular: str, plural: str
) -> set[uuid.UUID]:
    raw_items: list[Any] = []
    if singular in scope_cfg and scope_cfg[singular] is not None:
        raw_items.append(scope_cfg[singular])
    if plural in scope_cfg and scope_cfg[plural] is not None:
        plural_val = scope_cfg[plural]
        if not isinstance(plural_val, list | tuple):
            raise UnsafeCampaignConfigError(f"target_scope_json.{plural} must be a list.")
        raw_items.extend(plural_val)

    parsed: set[uuid.UUID] = set()
    for item in raw_items:
        try:
            parsed.add(item if isinstance(item, uuid.UUID) else uuid.UUID(str(item)))
        except (ValueError, TypeError) as exc:
            raise UnsafeCampaignConfigError(f"Invalid UUID in target_scope_json.{plural}.") from exc

    if not parsed:
        raise UnsafeCampaignConfigError(f"target_scope_json requires at least one '{singular}'.")
    return parsed


def _extract_group_targets(scope_cfg: Mapping[str, Any]) -> set[str]:
    raw_items: list[Any] = []
    for key in ("group", "groups", "group_ids"):
        val = scope_cfg.get(key)
        if val is None:
            continue
        if isinstance(val, str):
            raw_items.append(val)
        elif isinstance(val, list | tuple):
            raw_items.extend(val)
        else:
            raise UnsafeCampaignConfigError(f"target_scope_json.{key} has invalid type.")

    groups = {str(g).strip() for g in raw_items if isinstance(g, str) and g.strip()}
    if not groups:
        raise UnsafeCampaignConfigError("GROUP target scope requires at least one group name.")
    return groups


def _extract_ssid_filter(scope_cfg: Mapping[str, Any]) -> set[str] | None:
    raw_items: list[Any] = []
    has_filter = False
    for key in ("ssid", "ssids"):
        val = scope_cfg.get(key)
        if val is None:
            continue
        has_filter = True
        if isinstance(val, str):
            raw_items.append(val)
        elif isinstance(val, list | tuple):
            raw_items.extend(val)
        else:
            raise UnsafeCampaignConfigError(f"target_scope_json.{key} has invalid type.")

    if not has_filter:
        return None
    ssids = {str(s).strip() for s in raw_items if isinstance(s, str) and s.strip()}
    if not ssids:
        raise UnsafeCampaignConfigError("target_scope_json SSID filter must not be empty.")
    return ssids


def match_target_scope(
    target_scope: Mapping[str, Any],
    ap: CampaignTargetApProtocol,
    ssid: str | None,
) -> TargetSpecificity | None:
    """Evaluate whether ``target_scope`` matches ``ap`` (and optional ``ssid``)."""
    if not isinstance(target_scope, Mapping):
        raise UnsafeCampaignConfigError("target_scope_json must be an object.")

    raw_scope = target_scope.get("scope")
    if not isinstance(raw_scope, str) or not raw_scope.strip():
        raise UnsafeCampaignConfigError("target_scope_json.scope is required.")
    try:
        scope_kind = TargetScopeKind(raw_scope.strip().upper())
    except ValueError as exc:
        raise UnsafeCampaignConfigError(
            f"Unsupported target_scope_json.scope: {raw_scope!r}."
        ) from exc

    ssid_filter = _extract_ssid_filter(target_scope)
    ssid_specific = ssid_filter is not None
    if ssid_filter is not None:
        normalized_ssid = ssid.strip() if ssid is not None else ""
        if not normalized_ssid or normalized_ssid not in ssid_filter:
            return None

    scope_rank = TARGET_SCOPE_RANKS[scope_kind]

    if scope_kind == TargetScopeKind.AP:
        target_aps = _extract_uuid_targets(target_scope, "ap_id", "ap_ids")
        if ap.ap_id not in target_aps:
            return None
        return TargetSpecificity(
            scope=scope_kind, scope_rank=scope_rank, ssid_specific=ssid_specific
        )

    if scope_kind == TargetScopeKind.GROUP:
        target_groups = _extract_group_targets(target_scope)
        if not (set(ap.ap_groups) & target_groups):
            return None
        return TargetSpecificity(
            scope=scope_kind, scope_rank=scope_rank, ssid_specific=ssid_specific
        )

    if scope_kind == TargetScopeKind.LOCATION:
        target_locations = _extract_uuid_targets(target_scope, "location_id", "location_ids")
        matched_depths = [
            idx for idx, loc_id in enumerate(ap.location_path) if loc_id in target_locations
        ]
        if not matched_depths:
            return None
        return TargetSpecificity(
            scope=scope_kind,
            scope_rank=scope_rank,
            location_depth=max(matched_depths),
            ssid_specific=ssid_specific,
        )

    return TargetSpecificity(scope=scope_kind, scope_rank=scope_rank, ssid_specific=ssid_specific)


def _contains_script_tag(value: Any) -> bool:
    if isinstance(value, str):
        return "<script" in value.lower()
    if isinstance(value, Mapping):
        return any(_contains_script_tag(v) for v in value.values())
    if isinstance(value, list | tuple):
        return any(_contains_script_tag(item) for item in value)
    return False


def validate_campaign_safety(
    portal_flow_config: Mapping[str, Any],
    policy_config: Mapping[str, Any],
    *,
    allowed_redirect_hosts: Sequence[str] | None = None,
) -> None:
    """Validate campaign portal_flow_config and policy_config against SDD §3.2 & INV-2."""
    if not isinstance(portal_flow_config, Mapping) or not isinstance(policy_config, Mapping):
        raise UnsafeCampaignConfigError("Campaign flow and policy configs must be objects.")

    if portal_flow_config.get("schema_version") != "1.0":
        raise UnsafeCampaignConfigError("Unsupported portal_flow_config.schema_version.")

    flow_type = portal_flow_config.get("flow_type")
    if not isinstance(flow_type, str) or flow_type not in _ALLOWED_FLOW_TYPES:
        raise UnsafeCampaignConfigError("Unsupported portal_flow_config.flow_type.")

    locale = portal_flow_config.get("locale")
    if not isinstance(locale, str) or not locale.strip():
        raise UnsafeCampaignConfigError("portal_flow_config.locale must be a non-empty string.")

    steps = portal_flow_config.get("steps")
    if not isinstance(steps, list) or not steps:
        raise UnsafeCampaignConfigError("portal_flow_config.steps must be a non-empty list.")

    documents = portal_flow_config.get("documents")
    if documents is not None and not isinstance(documents, Mapping):
        raise UnsafeCampaignConfigError("portal_flow_config.documents must be an object.")

    if _contains_script_tag(portal_flow_config):
        raise UnsafeCampaignConfigError(
            "Arbitrary <script> tags are forbidden in portal_flow_config."
        )

    button_count = 0
    has_form = False
    has_access_terms = False

    for step in steps:
        if not isinstance(step, Mapping):
            raise UnsafeCampaignConfigError("Each step in portal_flow_config must be an object.")
        step_id = step.get("id")
        step_type = step.get("type")
        if not isinstance(step_id, str) or not step_id.strip():
            raise UnsafeCampaignConfigError("Each step must have a non-empty string id.")
        if not isinstance(step_type, str) or step_type not in _ALLOWED_STEP_TYPES:
            raise UnsafeCampaignConfigError(f"Unsupported step type: {step_type!r}.")

        if step_type == "button_connect":
            button_count += 1
        elif step_type == "form":
            has_form = True
        elif step_type == "consent":
            purpose = step.get("purpose")
            if purpose == "ACCESS_TERMS":
                has_access_terms = True
            elif purpose == "MARKETING":
                if step.get("default_checked") is True:
                    raise UnsafeCampaignConfigError(
                        "MARKETING consent must default to unchecked (INV-4 / ADR-005)."
                    )
                if step.get("required") is True:
                    raise UnsafeCampaignConfigError(
                        "MARKETING consent must be optional (required=False) (ADR-005)."
                    )
            else:
                raise UnsafeCampaignConfigError(f"Unsupported consent purpose: {purpose!r}.")

            doc_ref = step.get("doc_version_ref")
            if not isinstance(doc_ref, str) or not doc_ref.strip():
                raise UnsafeCampaignConfigError(
                    "Consent step requires a non-empty doc_version_ref."
                )
            if documents is None or doc_ref not in documents:
                raise UnsafeCampaignConfigError(
                    f"Consent doc_version_ref {doc_ref!r} missing from documents."
                )
            doc_entry = documents[doc_ref]
            if not isinstance(doc_entry, Mapping):
                raise UnsafeCampaignConfigError(f"Consent document {doc_ref!r} must be an object.")
            doc_text = doc_entry.get("text")
            doc_version = doc_entry.get("version")
            if not isinstance(doc_text, str) or not doc_text.strip():
                raise UnsafeCampaignConfigError(
                    f"Consent document {doc_ref!r} requires non-empty text."
                )
            if not isinstance(doc_version, str) or not doc_version.strip():
                raise UnsafeCampaignConfigError(
                    f"Consent document {doc_ref!r} requires non-empty version."
                )

    if button_count != 1:
        raise UnsafeCampaignConfigError(
            "portal_flow_config must contain exactly one button_connect."
        )
    if has_form and not has_access_terms:
        raise UnsafeCampaignConfigError("Form flows require an ACCESS_TERMS consent step.")

    redirect_url = portal_flow_config.get("redirect_after_connect")
    if not isinstance(redirect_url, str) or not redirect_url.strip().lower().startswith("https://"):
        raise UnsafeCampaignConfigError("redirect_after_connect must be an https:// URL.")
    try:
        parsed_url = _HTTP_URL_ADAPTER.validate_python(redirect_url.strip())
    except ValidationError as exc:
        raise UnsafeCampaignConfigError("redirect_after_connect URL is malformed.") from exc
    if parsed_url.username is not None or parsed_url.password is not None or not parsed_url.host:
        raise UnsafeCampaignConfigError("redirect_after_connect URL must not embed credentials.")

    if allowed_redirect_hosts is not None:
        allowset = {h.strip().lower() for h in allowed_redirect_hosts if h and h.strip()}
        if parsed_url.host.lower() not in allowset:
            raise UnsafeCampaignConfigError("redirect_after_connect host is not in allowlist.")

    for key in _POLICY_POSITIVE_INT_KEYS:
        if key in policy_config and policy_config[key] is not None:
            val = policy_config[key]
            if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
                raise UnsafeCampaignConfigError(f"policy_config.{key} must be a positive integer.")


def _datetime_epoch_us(dt: datetime) -> int:
    utc_dt = ensure_utc(dt)
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    delta = utc_dt - epoch
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


class CampaignResolver:
    """Deterministic campaign resolver following SDD §4.3."""

    def __init__(
        self,
        repository: CampaignRepository,
        *,
        allowed_redirect_hosts: Sequence[str] | None = None,
        require_redirect_allowlist: bool = False,
    ) -> None:
        self._repository = repository
        self._allowed_redirect_hosts = (
            tuple(allowed_redirect_hosts) if allowed_redirect_hosts is not None else None
        )
        self._require_redirect_allowlist = require_redirect_allowlist

    async def resolve(
        self,
        ap: CampaignTargetApProtocol,
        ssid: str | None = None,
        now: datetime | None = None,
        *,
        ap_groups: Sequence[str] | None = None,
        allowed_redirect_hosts: Sequence[str] | None = None,
    ) -> ResolvedCampaign:
        """Resolve the single winning campaign revision for ``ap`` at ``now`` (UTC)."""
        effective_redirect_hosts = (
            tuple(allowed_redirect_hosts)
            if allowed_redirect_hosts is not None
            else self._allowed_redirect_hosts
        )
        if self._require_redirect_allowlist and not effective_redirect_hosts:
            raise UnsafeCampaignConfigError(
                "Redirect host allowlist is required under fail-closed policy."
            )

        if now is None:
            now_utc = utc_now()
        else:
            try:
                now_utc = ensure_utc(now)
            except ValueError as exc:
                raise CampaignResolutionError(
                    "Resolver requires a timezone-aware UTC datetime."
                ) from exc

        if not ap.location_path or ap.location_path[-1] != ap.location_id:
            raise CampaignResolutionError("AP location_path is invalid or incomplete.")

        effective_ap: CampaignTargetApProtocol = ap
        if ap_groups is not None:
            effective_ap = CampaignTargetContext(
                tenant_id=ap.tenant_id,
                ap_id=ap.ap_id,
                location_id=ap.location_id,
                location_path=ap.location_path,
                ap_groups=tuple(g.strip() for g in ap_groups if g and g.strip()),
                effective_timezone=ap.effective_timezone,
            )

        try:
            raw_candidates = await self._repository.list_active_candidates(effective_ap.tenant_id)
        except SwmError:
            raise
        except Exception as exc:
            raise CampaignResolutionError("Failed to load campaign candidates.") from exc

        default_candidates: list[tuple[CampaignCandidateRecord, datetime]] = []
        regular_candidates: list[tuple[CampaignCandidateRecord, datetime]] = []
        for candidate in raw_candidates:
            if candidate.tenant_id != effective_ap.tenant_id:
                continue
            if candidate.campaign_status != CampaignStatus.ACTIVE:
                continue
            if candidate.revision_status != CampaignRevisionStatus.PUBLISHED:
                continue
            if candidate.activated_at is None:
                continue
            try:
                activated_utc = ensure_utc(candidate.activated_at)
            except ValueError as exc:
                if candidate.is_default:
                    raise UnsafeCampaignConfigError(
                        "Campaign activated_at must be timezone-aware UTC."
                    ) from exc
                logger.error(
                    "Skipping malformed regular campaign candidate.",
                    extra={
                        "tenant_id": str(effective_ap.tenant_id),
                        "campaign_id": str(candidate.campaign_id),
                        "revision_id": str(candidate.revision_id),
                    },
                )
                continue
            if activated_utc > now_utc:
                continue
            if candidate.is_default:
                default_candidates.append((candidate, activated_utc))
            else:
                regular_candidates.append((candidate, activated_utc))

        matched_regular: list[tuple[CampaignCandidateRecord, datetime, TargetSpecificity]] = []
        for candidate, activated_utc in regular_candidates:
            try:
                specificity = match_target_scope(candidate.target_scope_json, effective_ap, ssid)
                if specificity is None:
                    continue
                if not is_schedule_active(
                    candidate.schedule_config, now_utc, effective_ap.effective_timezone
                ):
                    continue
            except UnsafeCampaignConfigError:
                logger.error(
                    "Skipping malformed regular campaign candidate.",
                    extra={
                        "tenant_id": str(effective_ap.tenant_id),
                        "campaign_id": str(candidate.campaign_id),
                        "revision_id": str(candidate.revision_id),
                    },
                )
                continue
            matched_regular.append((candidate, activated_utc, specificity))

        if matched_regular:
            matched_regular.sort(
                key=lambda item: (
                    -item[0].priority,
                    -item[2].scope_rank,
                    -item[2].location_depth,
                    -(1 if item[2].ssid_specific else 0),
                    -_datetime_epoch_us(item[1]),
                    str(item[0].campaign_id),
                    str(item[0].revision_id),
                )
            )
            winner, winner_activated_at, winner_spec = matched_regular[0]
            top_rank_key = (
                winner.priority,
                winner_spec.as_tuple(),
                _datetime_epoch_us(winner_activated_at),
            )
            tied = [
                c.campaign_id
                for c, act, spec in matched_regular
                if (c.priority, spec.as_tuple(), _datetime_epoch_us(act)) == top_rank_key
            ]
            tie_detected = len(tied) > 1
            if tie_detected:
                logger.warning(
                    "Campaign resolution tie detected; breaking tie by campaign_id ASC.",
                    extra={
                        "tenant_id": str(effective_ap.tenant_id),
                        "ap_id": str(effective_ap.ap_id),
                        "winner_campaign_id": str(winner.campaign_id),
                        "tied_campaign_ids": [str(cid) for cid in tied],
                        "priority": winner.priority,
                    },
                )

            validate_campaign_safety(
                winner.portal_flow_config,
                winner.policy_config,
                allowed_redirect_hosts=effective_redirect_hosts,
            )
            return ResolvedCampaign(
                tenant_id=winner.tenant_id,
                campaign_id=winner.campaign_id,
                campaign_name=winner.campaign_name,
                revision_id=winner.revision_id,
                revision_no=winner.revision_no,
                is_default=False,
                is_fallback=False,
                priority=winner.priority,
                activated_at=winner_activated_at,
                specificity=winner_spec,
                portal_flow_config=deepcopy(winner.portal_flow_config),
                policy_config=deepcopy(winner.policy_config),
                tie_detected=tie_detected,
                tied_campaign_ids=tuple(tied) if tie_detected else (),
            )

        # Fallback to Default Campaign (SDD §4.3)
        if not default_candidates:
            raise DefaultCampaignMissingError(
                "No matching campaign and no active Default Campaign."
            )
        if len(default_candidates) > 1:
            raise UnsafeCampaignConfigError("Multiple active Default Campaigns found for tenant.")

        default_camp, default_activated_at = default_candidates[0]
        if not is_schedule_active(
            default_camp.schedule_config, now_utc, effective_ap.effective_timezone
        ):
            raise DefaultCampaignMissingError("Default Campaign schedule is not active.")

        default_spec = (
            match_target_scope(default_camp.target_scope_json, effective_ap, None)
            if default_camp.target_scope_json
            else TargetSpecificity(
                scope=TargetScopeKind.ALL_TENANT,
                scope_rank=TARGET_SCOPE_RANKS[TargetScopeKind.ALL_TENANT],
            )
        )
        if default_spec is None:
            raise DefaultCampaignMissingError(
                "Default Campaign target scope does not match tenant AP."
            )

        validate_campaign_safety(
            default_camp.portal_flow_config,
            default_camp.policy_config,
            allowed_redirect_hosts=effective_redirect_hosts,
        )

        return ResolvedCampaign(
            tenant_id=default_camp.tenant_id,
            campaign_id=default_camp.campaign_id,
            campaign_name=default_camp.campaign_name,
            revision_id=default_camp.revision_id,
            revision_no=default_camp.revision_no,
            is_default=True,
            is_fallback=True,
            priority=default_camp.priority,
            activated_at=default_activated_at,
            specificity=default_spec,
            portal_flow_config=deepcopy(default_camp.portal_flow_config),
            policy_config=deepcopy(default_camp.policy_config),
        )


__all__ = [
    "CampaignResolver",
    "is_schedule_active",
    "load_iana_timezone",
    "match_target_scope",
    "validate_campaign_safety",
]
