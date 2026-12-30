"""PortalService: vendor-agnostic portal runtime & atomic state machine (SDD §2; INV-1..5)."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from swm.adapters.base import EntryContext, GrantAction, VendorAdapter
from swm.adapters.errors import (
    AdapterNotSupportedError,
    AdapterValidationError,
    InvalidGrantTargetError,
)
from swm.adapters.registry import AdapterRegistry
from swm.config import Settings
from swm.core.crypto import hash_identifier
from swm.core.errors import FailClosedError, SwmError
from swm.core.logging import get_correlation_id
from swm.core.security import (
    constant_time_equals,
    generate_attempt_token,
    generate_csrf_token,
    hash_token,
    verify_csrf_token,
)
from swm.core.time import ensure_utc, utc_now
from swm.db.enums import (
    AnalyticsEventSource,
    AnalyticsEventType,
    PortalAttemptStatus,
    SessionLifecycleState,
    SessionObservationState,
    SourceChannel,
)
from swm.modules.analytics import EventIngest, EventInput
from swm.modules.cms import CampaignResolver
from swm.modules.delivery.errors import (
    AttemptExpiredError,
    AttemptNotFoundError,
    AttemptReplayError,
    CsrfValidationError,
)
from swm.modules.delivery.models import (
    NetworkSessionRecord,
    PortalAttemptRecord,
    PortalDecisionChoice,
    PortalDecisionInput,
    PortalDecisionResult,
    PortalEntryResult,
    PortalStatusResult,
)
from swm.modules.delivery.repository import DeliveryRepository
from swm.modules.delivery.state_machine import EXPIRABLE_ATTEMPT_STATUSES
from swm.modules.nms import ApBindingSpoofError, ApRegistry, NmsBindingError, ResolvedApContext

logger = logging.getLogger("swm.modules.delivery")

_REQUIRED_TIER1_CAPABILITIES: tuple[str, ...] = (
    "parse_entry_request",
    "validate_grant_target",
    "build_grant_action",
    "build_decline_action",
    "extract_reconciliation_keys",
)
_REDACTED_PLACEHOLDER_MAC = "02:00:00:00:00:00"
_SENSITIVE_CONTEXT_KEYS = frozenset(
    {
        "mac",
        "client_mac",
        "apmac",
        "ap_mac",
        "ip",
        "client_ip",
        "url",
        "token",
        "attempt_token",
        "csrf_token",
        "password",
        "secret",
    }
)
_RAW_MAC_RE = re.compile(
    r"(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}"
    r"|(?:[0-9a-fA-F]{4}\.){2}[0-9a-fA-F]{4}"
    r"|(?<![0-9a-fA-F])[0-9a-fA-F]{12}(?![0-9a-fA-F])"
)
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)


def _contains_raw_mac(value: str) -> bool:
    return bool(_RAW_MAC_RE.search(_UUID_RE.sub("", value)))


def _sanitize_vendor_context(vendor_context: Mapping[str, str]) -> dict[str, str]:
    """Keep only non-PII reconstruction fields; strip raw MACs, IPs, URLs, and secrets."""
    sanitized: dict[str, str] = {}
    for key, val in vendor_context.items():
        norm_key = str(key).strip()
        if not norm_key or norm_key.lower() in _SENSITIVE_CONTEXT_KEYS:
            continue
        if not isinstance(val, str):
            continue
        if _contains_raw_mac(val):
            continue
        sanitized[norm_key] = val
    return sanitized


def _assert_tier1_supported(adapter: VendorAdapter) -> None:
    matrix = adapter.capabilities()
    for cap in _REQUIRED_TIER1_CAPABILITIES:
        if not matrix.is_supported(cap):
            raise AdapterNotSupportedError(
                vendor_code=matrix.vendor_code,
                operation=cap,
                capability_state=matrix.state_of(cap).value,
            )


class PortalService:
    """Vendor-agnostic Captive Portal runtime & atomic state machine (SDD §2.1–2.4)."""

    def __init__(
        self,
        repository: DeliveryRepository,
        adapter_registry: AdapterRegistry,
        ap_registry: ApRegistry,
        campaign_resolver: CampaignResolver,
        event_ingest: EventIngest,
        *,
        app_secret_key: str,
        mac_hash_pepper: str,
        mac_hash_key_version: str = "v1",
        default_attempt_ttl_seconds: int = 300,
        max_attempt_ttl_seconds: int = 1800,
        clock: Callable[[], datetime] = utc_now,
        token_generator: Callable[[], str] = generate_attempt_token,
        correlation_id_generator: Callable[[], str] | None = None,
    ) -> None:
        if not app_secret_key or not app_secret_key.strip():
            raise ValueError("app_secret_key must not be empty.")
        if not mac_hash_pepper or not mac_hash_pepper.strip():
            raise ValueError("mac_hash_pepper must not be empty.")
        if default_attempt_ttl_seconds < 1 or max_attempt_ttl_seconds < default_attempt_ttl_seconds:
            raise ValueError("Invalid attempt TTL bounds.")

        self._repository = repository
        self._adapter_registry = adapter_registry
        self._ap_registry = ap_registry
        self._campaign_resolver = campaign_resolver
        self._event_ingest = event_ingest
        self._app_secret_key = app_secret_key
        self._mac_hash_pepper = mac_hash_pepper
        self._mac_hash_key_version = mac_hash_key_version
        self._default_attempt_ttl_seconds = default_attempt_ttl_seconds
        self._max_attempt_ttl_seconds = max_attempt_ttl_seconds
        self._clock = clock
        self._token_generator = token_generator
        self._correlation_id_generator = correlation_id_generator or (lambda: str(uuid.uuid4()))

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        repository: DeliveryRepository,
        adapter_registry: AdapterRegistry,
        ap_registry: ApRegistry,
        campaign_resolver: CampaignResolver,
        event_ingest: EventIngest,
        clock: Callable[[], datetime] = utc_now,
    ) -> PortalService:
        """Construct ``PortalService`` from runtime ``Settings``."""
        return cls(
            repository=repository,
            adapter_registry=adapter_registry,
            ap_registry=ap_registry,
            campaign_resolver=campaign_resolver,
            event_ingest=event_ingest,
            app_secret_key=settings.effective_csrf_secret_key.get_secret_value(),
            mac_hash_pepper=settings.mac_hash_pepper.get_secret_value(),
            mac_hash_key_version=settings.mac_hash_key_version,
            default_attempt_ttl_seconds=settings.attempt_token_ttl_seconds,
            clock=clock,
        )

    def _resolve_correlation_id(self, explicit: str | None) -> str:
        if explicit is not None and explicit.strip():
            return explicit.strip()
        active = get_correlation_id()
        if active is not None and active.strip():
            return active.strip()
        return self._correlation_id_generator()

    async def _select_adapter_and_parse(
        self,
        *,
        query: Mapping[str, str],
        headers: Mapping[str, str],
        vendor_code: str | None,
    ) -> tuple[VendorAdapter, EntryContext, ResolvedApContext]:
        """Select adapter polymorphically (INV-5) and resolve authoritative AP context (INV-2)."""
        if vendor_code is not None:
            adapter = self._adapter_registry.get(vendor_code)
            _assert_tier1_supported(adapter)
            entry_ctx = adapter.parse_entry_request(query, headers)
            recon_keys = adapter.extract_reconciliation_keys(entry_ctx)
            resolved_ap = await self._ap_registry.get_by_entry_context(
                entry_ctx,
                ap_mac_hash=recon_keys.ap_mac_hash,
            )
            if resolved_ap.vendor_code != entry_ctx.vendor_code:
                raise ApBindingSpoofError("Resolved AP vendor does not match entry context.")
            return adapter, entry_ctx, resolved_ap

        registered_codes = self._adapter_registry.list_vendor_codes()
        if not registered_codes:
            raise FailClosedError("No vendor adapters are registered.")

        parsed_candidates: list[tuple[VendorAdapter, EntryContext]] = []
        last_not_supported: AdapterNotSupportedError | None = None
        for code in registered_codes:
            candidate_adapter = self._adapter_registry.get(code)
            try:
                _assert_tier1_supported(candidate_adapter)
            except AdapterNotSupportedError as exc:
                last_not_supported = exc
                continue
            try:
                ctx = candidate_adapter.parse_entry_request(query, headers)
            except AdapterValidationError:
                continue
            parsed_candidates.append((candidate_adapter, ctx))

        if not parsed_candidates:
            if last_not_supported is not None and len(registered_codes) == 1:
                raise last_not_supported
            raise AdapterValidationError("Unable to parse portal entry request.")

        if len(parsed_candidates) == 1:
            adapter, entry_ctx = parsed_candidates[0]
            recon_keys = adapter.extract_reconciliation_keys(entry_ctx)
            resolved_ap = await self._ap_registry.get_by_entry_context(
                entry_ctx,
                ap_mac_hash=recon_keys.ap_mac_hash,
            )
            if resolved_ap.vendor_code != entry_ctx.vendor_code:
                raise ApBindingSpoofError("Resolved AP vendor does not match entry context.")
            return adapter, entry_ctx, resolved_ap

        resolved_matches: list[tuple[VendorAdapter, EntryContext, ResolvedApContext]] = []
        last_binding_error: NmsBindingError | None = None
        for candidate_adapter, ctx in parsed_candidates:
            recon_keys = candidate_adapter.extract_reconciliation_keys(ctx)
            try:
                resolved = await self._ap_registry.get_by_entry_context(
                    ctx,
                    ap_mac_hash=recon_keys.ap_mac_hash,
                )
            except NmsBindingError as exc:
                last_binding_error = exc
                continue
            if resolved.vendor_code != ctx.vendor_code:
                last_binding_error = ApBindingSpoofError(
                    "Resolved AP vendor does not match entry context."
                )
                continue
            resolved_matches.append((candidate_adapter, ctx, resolved))

        if len(resolved_matches) == 1:
            return resolved_matches[0]
        if not resolved_matches:
            if last_binding_error is not None:
                raise last_binding_error
            raise ApBindingSpoofError("Access point binding could not be resolved.")
        raise ApBindingSpoofError("Ambiguous portal entry matched multiple AP bindings.")

    def _compute_ttl_seconds(self, policy_config: Mapping[str, Any]) -> int:
        raw_ttl = policy_config.get("attempt_token_ttl_s")
        if isinstance(raw_ttl, int) and not isinstance(raw_ttl, bool) and raw_ttl > 0:
            return min(raw_ttl, self._max_attempt_ttl_seconds)
        return self._default_attempt_ttl_seconds

    async def _best_effort_emit_event(
        self,
        *,
        tenant_id: uuid.UUID,
        event_type: AnalyticsEventType,
        source_event_id: str,
        occurred_at: datetime,
        attempt_id: uuid.UUID | None = None,
        session_id: uuid.UUID | None = None,
        campaign_revision_id: uuid.UUID | None = None,
        location_id: uuid.UUID | None = None,
        ap_id: uuid.UUID | None = None,
        source_channel: SourceChannel = SourceChannel.WIFI,
        payload: dict[str, Any] | None = None,
    ) -> None:
        try:
            await self._event_ingest.record(
                EventInput(
                    tenant_id=tenant_id,
                    source=AnalyticsEventSource.SERVER,
                    source_event_id=source_event_id,
                    event_type=event_type,
                    source_channel=source_channel,
                    occurred_at=occurred_at,
                    attempt_id=attempt_id,
                    session_id=session_id,
                    campaign_revision_id=campaign_revision_id,
                    location_id=location_id,
                    ap_id=ap_id,
                    payload=payload or {},
                )
            )
        except Exception:
            logger.warning(
                "Best-effort analytics emission failed",
                extra={
                    "tenant_id": str(tenant_id),
                    "event_type": event_type.value,
                },
            )

    async def enter(
        self,
        query: Mapping[str, str],
        headers: Mapping[str, str],
        *,
        vendor_code: str | None = None,
        allowed_redirect_hosts: Sequence[str] | None = None,
        correlation_id: str | None = None,
        source_channel: SourceChannel = SourceChannel.WIFI,
    ) -> PortalEntryResult:
        """Process captive portal entry: parse, resolve AP/campaign, create RENDERED attempt."""
        corr_id = self._resolve_correlation_id(correlation_id)
        now_utc = ensure_utc(self._clock())

        adapter, entry_ctx, resolved_ap = await self._select_adapter_and_parse(
            query=query,
            headers=headers,
            vendor_code=vendor_code,
        )

        recon_keys = adapter.extract_reconciliation_keys(entry_ctx)
        client_ip_hash = (
            hash_identifier(
                entry_ctx.client_ip,
                self._mac_hash_pepper,
                key_version=self._mac_hash_key_version,
            )
            if entry_ctx.client_ip
            else None
        )

        # Early Fail-Closed validation of grant target before creating an attempt (INV-2).
        try:
            adapter.validate_grant_target(entry_ctx, list(resolved_ap.allowed_grant_hosts))
        except InvalidGrantTargetError as exc:
            await self._best_effort_emit_event(
                tenant_id=resolved_ap.tenant_id,
                event_type=AnalyticsEventType.ERROR,
                source_event_id=f"delivery:enter_grant_target_err:{corr_id}",
                occurred_at=now_utc,
                location_id=resolved_ap.location_id,
                ap_id=resolved_ap.ap_id,
                source_channel=source_channel,
                payload={"reason": exc.code.value},
            )
            raise

        try:
            resolved_campaign = await self._campaign_resolver.resolve(
                resolved_ap,
                ssid=resolved_ap.resolved_ssid or entry_ctx.ssid,
                now=now_utc,
                allowed_redirect_hosts=allowed_redirect_hosts,
            )
        except SwmError as exc:
            await self._best_effort_emit_event(
                tenant_id=resolved_ap.tenant_id,
                event_type=AnalyticsEventType.ERROR,
                source_event_id=f"delivery:enter_campaign_err:{corr_id}",
                occurred_at=now_utc,
                location_id=resolved_ap.location_id,
                ap_id=resolved_ap.ap_id,
                source_channel=source_channel,
                payload={"reason": exc.code.value},
            )
            raise

        raw_token = self._token_generator()
        token_hash = hash_token(raw_token)
        ttl_seconds = self._compute_ttl_seconds(resolved_campaign.policy_config)
        expires_at = now_utc + timedelta(seconds=ttl_seconds)
        attempt_id = uuid.uuid4()

        raw_redirect = resolved_campaign.portal_flow_config.get("redirect_after_connect")
        redirect_after_connect = (
            raw_redirect.strip() if isinstance(raw_redirect, str) and raw_redirect.strip() else None
        )
        redacted_context: dict[str, Any] = {
            "vendor_code": resolved_ap.vendor_code,
            "ap_identifier": resolved_ap.ap_identifier,
            "ssid": resolved_ap.resolved_ssid or entry_ctx.ssid,
            "vendor_context": _sanitize_vendor_context(entry_ctx.vendor_context),
            "correlation_key": recon_keys.correlation_key,
            "ap_mac_hash": recon_keys.ap_mac_hash,
            "acct_session_id": recon_keys.acct_session_id,
            "location_id": str(resolved_ap.location_id),
            "location_code": resolved_ap.location_code,
            "location_type": resolved_ap.location_type.value,
            "location_timezone": resolved_ap.location_timezone,
        }
        if redirect_after_connect is not None:
            redacted_context["redirect_after_connect"] = redirect_after_connect

        init_attempt = PortalAttemptRecord(
            attempt_id=attempt_id,
            tenant_id=resolved_ap.tenant_id,
            ap_id=resolved_ap.ap_id,
            campaign_revision_id=resolved_campaign.revision_id,
            token_hash=token_hash,
            status=PortalAttemptStatus.INIT,
            client_mac_hash=recon_keys.client_mac_hash,
            client_ip_hash=client_ip_hash,
            entry_vendor_context_redacted=redacted_context,
            expires_at=expires_at,
            correlation_id=corr_id,
            source_channel=source_channel,
            created_at=now_utc,
        )

        created_attempt = await self._repository.create_attempt(init_attempt)
        try:
            rendered_update = await self._repository.transition_status(
                created_attempt.attempt_id,
                created_attempt.tenant_id,
                PortalAttemptStatus.INIT,
                PortalAttemptStatus.RENDERED,
            )
            if rendered_update.rowcount != 1 or rendered_update.attempt is None:
                raise FailClosedError("Failed to transition portal attempt to RENDERED.")
            rendered_attempt = rendered_update.attempt

            await self._event_ingest.record(
                EventInput(
                    tenant_id=rendered_attempt.tenant_id,
                    source=AnalyticsEventSource.SERVER,
                    source_event_id=f"delivery:portal_started:{rendered_attempt.attempt_id}",
                    event_type=AnalyticsEventType.PORTAL_STARTED,
                    source_channel=source_channel,
                    occurred_at=now_utc,
                    attempt_id=rendered_attempt.attempt_id,
                    campaign_revision_id=rendered_attempt.campaign_revision_id,
                    location_id=resolved_ap.location_id,
                    ap_id=rendered_attempt.ap_id,
                    payload={"is_fallback_campaign": resolved_campaign.is_fallback},
                )
            )
        except Exception as exc:
            try:
                await self._repository.mark_error(
                    created_attempt.attempt_id, created_attempt.tenant_id
                )
            except Exception:
                logger.warning(
                    "Failed to mark portal attempt as ERROR during enter rollback",
                    extra={"attempt_id": str(created_attempt.attempt_id)},
                )
            await self._best_effort_emit_event(
                tenant_id=created_attempt.tenant_id,
                event_type=AnalyticsEventType.ERROR,
                source_event_id=f"delivery:enter_render_err:{created_attempt.attempt_id}",
                occurred_at=now_utc,
                attempt_id=created_attempt.attempt_id,
                campaign_revision_id=created_attempt.campaign_revision_id,
                location_id=resolved_ap.location_id,
                ap_id=created_attempt.ap_id,
                source_channel=source_channel,
                payload={"stage": "render"},
            )
            if isinstance(exc, SwmError):
                raise
            raise FailClosedError("Failed to render portal attempt.") from exc

        csrf_token = generate_csrf_token(str(rendered_attempt.attempt_id), self._app_secret_key)
        locale = str(
            resolved_campaign.portal_flow_config.get("locale") or resolved_ap.tenant_locale
        )

        return PortalEntryResult(
            attempt_id=rendered_attempt.attempt_id,
            tenant_id=rendered_attempt.tenant_id,
            ap_id=rendered_attempt.ap_id,
            location_id=resolved_ap.location_id,
            campaign_id=resolved_campaign.campaign_id,
            campaign_revision_id=rendered_attempt.campaign_revision_id,
            status=rendered_attempt.status,
            attempt_token=raw_token,
            csrf_token=csrf_token,
            expires_at=rendered_attempt.expires_at,
            correlation_id=corr_id,
            portal_flow_config=resolved_campaign.portal_flow_config,
            policy_config=resolved_campaign.policy_config,
            locale=locale,
            is_fallback_campaign=resolved_campaign.is_fallback,
        )

    def _reconstruct_entry_context(
        self,
        attempt: PortalAttemptRecord,
        resolved_ap: ResolvedApContext,
    ) -> EntryContext:
        ctx_data = attempt.entry_vendor_context_redacted
        raw_vc = ctx_data.get("vendor_context")
        vendor_context: dict[str, str] = {}
        if isinstance(raw_vc, Mapping):
            vendor_context = {
                str(k): str(v)
                for k, v in raw_vc.items()
                if isinstance(k, str) and isinstance(v, str)
            }
        raw_ssid = ctx_data.get("ssid")
        ssid = raw_ssid if isinstance(raw_ssid, str) and raw_ssid.strip() else None
        raw_redirect = ctx_data.get("redirect_after_connect")
        redirect_after_connect = (
            raw_redirect.strip() if isinstance(raw_redirect, str) and raw_redirect.strip() else None
        )

        return EntryContext(
            vendor_code=resolved_ap.vendor_code,
            ap_identifier=resolved_ap.ap_identifier,
            ssid=ssid or resolved_ap.resolved_ssid,
            client_mac=_REDACTED_PLACEHOLDER_MAC,
            client_ip=None,
            vendor_context=vendor_context,
            redirect_after_connect=redirect_after_connect,
        )

    @staticmethod
    def _extract_location_id(attempt: PortalAttemptRecord) -> uuid.UUID | None:
        raw_loc = attempt.entry_vendor_context_redacted.get("location_id")
        if isinstance(raw_loc, str):
            try:
                return uuid.UUID(raw_loc)
            except ValueError:
                return None
        return None

    async def _handle_failed_atomic_decision(
        self,
        *,
        attempt_id: uuid.UUID,
        token_hash: str,
        now_utc: datetime,
        corr_id: str,
    ) -> None:
        existing = await self._repository.get_attempt(attempt_id)
        if existing is None or not constant_time_equals(existing.token_hash, token_hash):
            raise AttemptReplayError()

        location_id = self._extract_location_id(existing)
        if existing.status in EXPIRABLE_ATTEMPT_STATUSES:
            expire_result = await self._repository.atomic_mark_expired(attempt_id, now_utc)
            if expire_result.rowcount == 1:
                await self._best_effort_emit_event(
                    tenant_id=existing.tenant_id,
                    event_type=AnalyticsEventType.EXPIRED,
                    source_event_id=f"delivery:expired:{attempt_id}",
                    occurred_at=now_utc,
                    attempt_id=attempt_id,
                    campaign_revision_id=existing.campaign_revision_id,
                    location_id=location_id,
                    ap_id=existing.ap_id,
                    source_channel=existing.source_channel,
                    payload={"previous_status": existing.status.value},
                )
                raise AttemptExpiredError()

            refreshed = await self._repository.get_attempt(attempt_id)
            if refreshed is not None and refreshed.status == PortalAttemptStatus.EXPIRED:
                await self._best_effort_emit_event(
                    tenant_id=refreshed.tenant_id,
                    event_type=AnalyticsEventType.EXPIRED,
                    source_event_id=f"delivery:expired:{attempt_id}",
                    occurred_at=now_utc,
                    attempt_id=attempt_id,
                    campaign_revision_id=refreshed.campaign_revision_id,
                    location_id=self._extract_location_id(refreshed),
                    ap_id=refreshed.ap_id,
                    source_channel=refreshed.source_channel,
                    payload={"previous_status": refreshed.status.value},
                )
                raise AttemptExpiredError()
            if refreshed is not None:
                existing = refreshed
                location_id = self._extract_location_id(existing)

        if existing.status == PortalAttemptStatus.EXPIRED:
            await self._best_effort_emit_event(
                tenant_id=existing.tenant_id,
                event_type=AnalyticsEventType.EXPIRED,
                source_event_id=f"delivery:expired:{attempt_id}",
                occurred_at=now_utc,
                attempt_id=attempt_id,
                campaign_revision_id=existing.campaign_revision_id,
                location_id=location_id,
                ap_id=existing.ap_id,
                source_channel=existing.source_channel,
                payload={"previous_status": existing.status.value},
            )
            raise AttemptExpiredError()

        await self._best_effort_emit_event(
            tenant_id=existing.tenant_id,
            event_type=AnalyticsEventType.ERROR,
            source_event_id=f"delivery:replay:{attempt_id}:{corr_id}",
            occurred_at=now_utc,
            attempt_id=attempt_id,
            campaign_revision_id=existing.campaign_revision_id,
            location_id=location_id,
            ap_id=existing.ap_id,
            source_channel=existing.source_channel,
            payload={
                "reason": "replay_or_invalid_state",
                "attempt_status": existing.status.value,
            },
        )
        raise AttemptReplayError()

    async def decide(self, decision_input: PortalDecisionInput) -> PortalDecisionResult:
        """Atomically process user decision (ACCEPT/DECLINE) with anti-replay & INV-1.

        Transaction-boundary note (CP1-13): if an exception occurs after the atomic
        ``RENDERED -> CONSENTED`` transition, ``decide()`` transitions the attempt to
        ``ERROR`` and records an ``ERROR`` analytics event before re-raising. Callers
        managing an ``AsyncSession`` must commit that ``ERROR`` state rather than
        blindly rolling back the whole session.
        """
        corr_id = self._resolve_correlation_id(decision_input.correlation_id)

        if not verify_csrf_token(
            decision_input.csrf_token,
            str(decision_input.attempt_id),
            self._app_secret_key,
        ):
            raise CsrfValidationError()

        token_hash = hash_token(decision_input.attempt_token)
        now_utc = ensure_utc(self._clock())

        if decision_input.decision == PortalDecisionChoice.DECLINE:
            decline_update = await self._repository.atomic_transition_to_declined(
                decision_input.attempt_id,
                token_hash,
                now_utc,
            )
            if decline_update.rowcount == 0 or decline_update.attempt is None:
                await self._handle_failed_atomic_decision(
                    attempt_id=decision_input.attempt_id,
                    token_hash=token_hash,
                    now_utc=now_utc,
                    corr_id=corr_id,
                )
                raise AttemptReplayError()
            declined_attempt = decline_update.attempt

            ctx_data = declined_attempt.entry_vendor_context_redacted
            vendor_code = str(ctx_data.get("vendor_code") or "")
            ap_identifier = str(ctx_data.get("ap_identifier") or "")
            ap_mac_hash = ctx_data.get("ap_mac_hash")
            raw_ssid = ctx_data.get("ssid")
            ssid = raw_ssid if isinstance(raw_ssid, str) and raw_ssid.strip() else None

            resolved_ap = await self._ap_registry.get_by_binding(
                vendor_code=vendor_code,
                ap_identifier=ap_identifier,
                ssid=ssid,
                ap_mac_hash=ap_mac_hash if isinstance(ap_mac_hash, str) else None,
            )
            if (
                resolved_ap.tenant_id != declined_attempt.tenant_id
                or resolved_ap.ap_id != declined_attempt.ap_id
            ):
                raise ApBindingSpoofError("Resolved AP binding does not match portal attempt.")
            adapter = self._adapter_registry.get(resolved_ap.vendor_code)
            _assert_tier1_supported(adapter)
            entry_ctx = self._reconstruct_entry_context(declined_attempt, resolved_ap)
            decline_action = adapter.build_decline_action(entry_ctx)

            try:
                await self._event_ingest.record(
                    EventInput(
                        tenant_id=declined_attempt.tenant_id,
                        source=AnalyticsEventSource.SERVER,
                        source_event_id=f"delivery:consent_declined:{declined_attempt.attempt_id}",
                        event_type=AnalyticsEventType.CONSENT_DECLINED,
                        source_channel=declined_attempt.source_channel,
                        occurred_at=now_utc,
                        attempt_id=declined_attempt.attempt_id,
                        campaign_revision_id=declined_attempt.campaign_revision_id,
                        location_id=resolved_ap.location_id,
                        ap_id=declined_attempt.ap_id,
                        payload={},
                    )
                )
            except SwmError:
                raise
            except Exception as exc:
                raise FailClosedError("Failed to record decline event.") from exc
            return PortalDecisionResult(
                attempt_id=declined_attempt.attempt_id,
                status=declined_attempt.status,
                decision=PortalDecisionChoice.DECLINE,
                correlation_id=corr_id,
                session_id=None,
                session_lifecycle_state=None,
                grant_action=None,
                decline_action=decline_action,
            )

        # ACCEPT branch: atomic RENDERED -> CONSENTED (SDD §2.1, INV-2)
        consent_update = await self._repository.atomic_transition_to_consented(
            decision_input.attempt_id,
            token_hash,
            now_utc,
        )
        if consent_update.rowcount == 0 or consent_update.attempt is None:
            await self._handle_failed_atomic_decision(
                attempt_id=decision_input.attempt_id,
                token_hash=token_hash,
                now_utc=now_utc,
                corr_id=corr_id,
            )
            raise AttemptReplayError()
        consented_attempt = consent_update.attempt
        location_id = self._extract_location_id(consented_attempt)

        try:
            await self._event_ingest.record(
                EventInput(
                    tenant_id=consented_attempt.tenant_id,
                    source=AnalyticsEventSource.SERVER,
                    source_event_id=f"delivery:consent_accepted:{consented_attempt.attempt_id}",
                    event_type=AnalyticsEventType.CONSENT_ACCEPTED,
                    source_channel=consented_attempt.source_channel,
                    occurred_at=now_utc,
                    attempt_id=consented_attempt.attempt_id,
                    campaign_revision_id=consented_attempt.campaign_revision_id,
                    location_id=location_id,
                    ap_id=consented_attempt.ap_id,
                    payload={},
                )
            )

            ctx_data = consented_attempt.entry_vendor_context_redacted
            vendor_code = str(ctx_data.get("vendor_code") or "")
            ap_identifier = str(ctx_data.get("ap_identifier") or "")
            ap_mac_hash = ctx_data.get("ap_mac_hash")
            raw_ssid = ctx_data.get("ssid")
            ssid = raw_ssid if isinstance(raw_ssid, str) and raw_ssid.strip() else None
            acct_session_id = ctx_data.get("acct_session_id")

            resolved_ap = await self._ap_registry.get_by_binding(
                vendor_code=vendor_code,
                ap_identifier=ap_identifier,
                ssid=ssid,
                ap_mac_hash=ap_mac_hash if isinstance(ap_mac_hash, str) else None,
            )
            if (
                resolved_ap.tenant_id != consented_attempt.tenant_id
                or resolved_ap.ap_id != consented_attempt.ap_id
            ):
                raise ApBindingSpoofError("Resolved AP binding does not match portal attempt.")

            adapter = self._adapter_registry.get(resolved_ap.vendor_code)
            _assert_tier1_supported(adapter)
            entry_ctx = self._reconstruct_entry_context(consented_attempt, resolved_ap)

            target = adapter.validate_grant_target(entry_ctx, list(resolved_ap.allowed_grant_hosts))
            attempt_ref = f"{consented_attempt.attempt_id}:{decision_input.attempt_token}"
            grant_action: GrantAction = adapter.build_grant_action(entry_ctx, target, attempt_ref)

            # Defense-in-depth INV-2 check on adapter output
            allowed_host_set = {h.strip().lower() for h in resolved_ap.allowed_grant_hosts}
            if grant_action.target.url.scheme != "https" or (
                grant_action.target.host.lower() not in allowed_host_set
            ):
                raise InvalidGrantTargetError("Grant action target violates allowlist policy.")

            # INV-1: network_sessions MUST be created in PENDING state (never ACTIVE).
            pending_session = NetworkSessionRecord(
                session_id=uuid.uuid4(),
                tenant_id=consented_attempt.tenant_id,
                attempt_id=consented_attempt.attempt_id,
                ap_id=consented_attempt.ap_id,
                external_session_id=(
                    acct_session_id
                    if isinstance(acct_session_id, str) and acct_session_id.strip()
                    else None
                ),
                lifecycle_state=SessionLifecycleState.PENDING,
                observation_state=SessionObservationState.UNKNOWN,
                started_at=None,
                ended_at=None,
                last_observed_at=None,
                end_reason=None,
                bytes_in=0,
                bytes_out=0,
                location_snapshot={
                    "location_id": str(resolved_ap.location_id),
                    "location_code": resolved_ap.location_code,
                    "location_type": resolved_ap.location_type.value,
                    "location_timezone": resolved_ap.location_timezone,
                },
                created_at=now_utc,
                updated_at=now_utc,
                row_version=1,
            )

            (
                updated_attempt,
                created_session,
            ) = await self._repository.initiate_grant_and_create_pending_session(
                consented_attempt.attempt_id,
                consented_attempt.tenant_id,
                now_utc,
                pending_session,
            )
        except Exception as exc:
            try:
                await self._repository.mark_error(
                    consented_attempt.attempt_id, consented_attempt.tenant_id
                )
            except Exception:
                logger.warning(
                    "Failed to mark portal attempt as ERROR after grant failure",
                    extra={"attempt_id": str(consented_attempt.attempt_id)},
                )
            err_reason = exc.code.value if isinstance(exc, SwmError) else "FAIL_CLOSED"
            await self._best_effort_emit_event(
                tenant_id=consented_attempt.tenant_id,
                event_type=AnalyticsEventType.ERROR,
                source_event_id=f"delivery:grant_error:{consented_attempt.attempt_id}",
                occurred_at=now_utc,
                attempt_id=consented_attempt.attempt_id,
                campaign_revision_id=consented_attempt.campaign_revision_id,
                location_id=location_id,
                ap_id=consented_attempt.ap_id,
                source_channel=consented_attempt.source_channel,
                payload={"reason": err_reason},
            )
            if isinstance(exc, SwmError):
                raise
            raise FailClosedError("Failed to initiate grant action.") from exc

        try:
            await self._event_ingest.record(
                EventInput(
                    tenant_id=updated_attempt.tenant_id,
                    source=AnalyticsEventSource.SERVER,
                    source_event_id=f"delivery:grant_initiated:{updated_attempt.attempt_id}",
                    event_type=AnalyticsEventType.GRANT_INITIATED,
                    source_channel=updated_attempt.source_channel,
                    occurred_at=now_utc,
                    attempt_id=updated_attempt.attempt_id,
                    session_id=created_session.session_id,
                    campaign_revision_id=updated_attempt.campaign_revision_id,
                    location_id=resolved_ap.location_id,
                    ap_id=updated_attempt.ap_id,
                    payload={
                        "grant_method": grant_action.method.value,
                        "radius_expected": grant_action.radius_expected,
                        "session_lifecycle_state": created_session.lifecycle_state.value,
                    },
                )
            )
        except Exception as exc:
            raise FailClosedError(
                "Failed to record grant initiation event.",
                rollback_required=True,
            ) from exc

        return PortalDecisionResult(
            attempt_id=updated_attempt.attempt_id,
            status=updated_attempt.status,
            decision=PortalDecisionChoice.ACCEPT,
            correlation_id=corr_id,
            session_id=created_session.session_id,
            session_lifecycle_state=created_session.lifecycle_state,
            grant_action=grant_action,
            decline_action=None,
        )

    async def get_status(
        self,
        attempt_id: uuid.UUID,
        *,
        tenant_id: uuid.UUID | None = None,
        attempt_token: str | None = None,
    ) -> PortalStatusResult:
        """Return portal attempt & session status; ``connected=True`` iff ACTIVE (INV-1)."""
        attempt = await self._repository.get_attempt(attempt_id)
        if attempt is None:
            raise AttemptNotFoundError()
        if tenant_id is not None and attempt.tenant_id != tenant_id:
            raise AttemptNotFoundError()
        if attempt_token is not None and (
            not attempt_token.strip()
            or not constant_time_equals(attempt.token_hash, hash_token(attempt_token))
        ):
            raise AttemptNotFoundError()

        now_utc = ensure_utc(self._clock())
        if attempt.status in EXPIRABLE_ATTEMPT_STATUSES and attempt.expires_at <= now_utc:
            expired_update = await self._repository.atomic_mark_expired(attempt_id, now_utc)
            if expired_update.rowcount == 1 and expired_update.attempt is not None:
                attempt = expired_update.attempt
                await self._best_effort_emit_event(
                    tenant_id=attempt.tenant_id,
                    event_type=AnalyticsEventType.EXPIRED,
                    source_event_id=f"delivery:expired:{attempt.attempt_id}",
                    occurred_at=now_utc,
                    attempt_id=attempt.attempt_id,
                    campaign_revision_id=attempt.campaign_revision_id,
                    location_id=self._extract_location_id(attempt),
                    ap_id=attempt.ap_id,
                    source_channel=attempt.source_channel,
                    payload={"source": "get_status"},
                )

        session = await self._repository.get_session_by_attempt_id(attempt_id)
        connected = session is not None and session.lifecycle_state == SessionLifecycleState.ACTIVE

        return PortalStatusResult(
            attempt_id=attempt.attempt_id,
            attempt_status=attempt.status,
            session_id=session.session_id if session is not None else None,
            session_lifecycle_state=session.lifecycle_state if session is not None else None,
            session_observation_state=session.observation_state if session is not None else None,
            connected=connected,
            expires_at=attempt.expires_at,
            started_at=session.started_at if session is not None else None,
            ended_at=session.ended_at if session is not None else None,
            last_observed_at=session.last_observed_at if session is not None else None,
            correlation_id=attempt.correlation_id,
            checked_at=now_utc,
        )


__all__ = ["PortalService"]
