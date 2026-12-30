"""HPE Networking Instant On AP22 adapter (`hpe_instant_on`, CP1-07).

Implements Planning/04 §3 (Tier 1 SUPPORTED, Tier 2 UNSUPPORTED, fetch_telemetry UNKNOWN)
and enforces INV-2, INV-3, INV-4, INV-5, and TC-CP1-10.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import re
from collections.abc import Mapping, Sequence
from urllib.parse import urlsplit

from swm.adapters.base import (
    TIER1_CAPABILITY_KEYS,
    AdapterCapabilityMatrix,
    BaseVendorAdapter,
    CapabilityState,
    DeclineAction,
    EntryContext,
    GrantAction,
    GrantMethod,
    ReconciliationKeys,
    ValidatedGrantTarget,
    validate_https_grant_url,
)
from swm.adapters.errors import AdapterValidationError, InvalidGrantTargetError
from swm.config import Settings
from swm.core.crypto import contains_raw_mac, hash_mac, normalize_mac

logger = logging.getLogger(__name__)

HPE_INSTANT_ON_VENDOR_CODE = "hpe_instant_on"
ADAPTER_VERSION = "0.1.0"
DEFAULT_ALLOWED_GRANT_HOSTS: tuple[str, ...] = ("captive-2022.aio.cloudauth.net",)
DEFAULT_GRANT_PATH = "/cgi-bin/login"
REQUIRED_ENTRY_PARAMS: tuple[str, ...] = (
    "cmd",
    "mac",
    "network",
    "ip",
    "apmac",
    "site",
    "post",
    "url",
)
ALLOWED_CMDS: frozenset[str] = frozenset({"login"})

_MIN_SALT_BYTES = 16
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s")
_HOSTNAME_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)


def _validate_salt(mac_hash_salt: str | bytes) -> bytes:
    raw = mac_hash_salt.encode("utf-8") if isinstance(mac_hash_salt, str) else bytes(mac_hash_salt)
    if len(raw) < _MIN_SALT_BYTES:
        raise ValueError(f"mac_hash_salt must be at least {_MIN_SALT_BYTES} bytes.")
    return raw


def _validate_key_version(key_version: str) -> str:
    stripped = key_version.strip()
    if not stripped or ":" in stripped:
        raise ValueError("mac_hash_key_version must be non-empty and must not contain ':'.")
    return stripped


def _validate_grant_path(grant_path: str) -> str:
    stripped = grant_path.strip()
    if (
        not stripped.startswith("/")
        or _CONTROL_CHAR_RE.search(stripped)
        or _WHITESPACE_RE.search(stripped)
        or "//" in stripped
        or "?" in stripped
        or "#" in stripped
    ):
        raise ValueError("grant_path must be a clean absolute URL path starting with '/'.")
    return stripped


def _require_clean_param(query: Mapping[str, str], name: str, *, max_len: int) -> str:
    raw = query.get(name)
    if raw is None:
        raise AdapterValidationError(f"Missing required entry parameter '{name}'.")
    stripped = raw.strip()
    if not stripped or len(stripped) > max_len or _CONTROL_CHAR_RE.search(stripped):
        raise AdapterValidationError(f"Invalid entry parameter '{name}'.")
    return stripped


class HpeInstantOnAdapter(BaseVendorAdapter):
    """VendorAdapter for HPE Networking Instant On AP22 (Firmware 3.4.2.0)."""

    def __init__(
        self,
        *,
        mac_hash_salt: str | bytes,
        mac_hash_key_version: str = "v1",
        default_allowed_hosts: Sequence[str] = DEFAULT_ALLOWED_GRANT_HOSTS,
        grant_path: str = DEFAULT_GRANT_PATH,
    ) -> None:
        self._mac_hash_salt: bytes = _validate_salt(mac_hash_salt)
        self._mac_hash_key_version: str = _validate_key_version(mac_hash_key_version)
        self._grant_path: str = _validate_grant_path(grant_path)
        normalized_hosts = tuple(
            h.strip().lower() for h in default_allowed_hosts if h and h.strip()
        )
        if not normalized_hosts:
            raise ValueError("default_allowed_hosts must contain at least one host.")
        self._default_allowed_hosts: tuple[str, ...] = normalized_hosts

    @classmethod
    def from_settings(cls, settings: Settings) -> HpeInstantOnAdapter:
        """Instantiate adapter using runtime Settings (no hardcoded production secret)."""
        return cls(
            mac_hash_salt=settings.mac_hash_pepper.get_secret_value(),
            mac_hash_key_version=settings.mac_hash_key_version,
        )

    @property
    def default_allowed_hosts(self) -> tuple[str, ...]:
        """Default allowlisted grant hosts when configuring a new AP22 binding."""
        return self._default_allowed_hosts

    def capabilities(self) -> AdapterCapabilityMatrix:
        """Publish truthful AP22 capabilities (INV-3, Planning/04 §3.3)."""
        return AdapterCapabilityMatrix(
            vendor_code=HPE_INSTANT_ON_VENDOR_CODE,
            adapter_version=ADAPTER_VERSION,
            tier1=dict.fromkeys(TIER1_CAPABILITY_KEYS, CapabilityState.SUPPORTED),
            tier2={
                "discover": CapabilityState.UNSUPPORTED,
                "provision": CapabilityState.UNSUPPORTED,
                "readback": CapabilityState.UNSUPPORTED,
                "disconnect_session": CapabilityState.UNSUPPORTED,
                "apply_policy": CapabilityState.UNSUPPORTED,
                "fetch_telemetry": CapabilityState.UNKNOWN,
            },
            grant_methods=[GrantMethod.HTML_FORM_POST, GrantMethod.RADIUS_AUTH],
            notes=(
                "HPE Instant On AP22 (Firmware 3.4.2.0): Tier 1 + RADIUS Auth/Acct SUPPORTED; "
                "Tier 2 active control UNSUPPORTED (manual Runbook + Snapshot); "
                "fetch_telemetry UNKNOWN; HTML_FORM_POST fields pending live CP1-17 verification."
            ),
        )

    def parse_entry_request(
        self, query: Mapping[str, str], headers: Mapping[str, str]
    ) -> EntryContext:
        """Parse and validate all 8 AP22 redirect parameters without logging raw MAC/PII."""
        _ = headers  # Reserved for future header checks; never trust client headers for tenant.
        try:
            cmd = _require_clean_param(query, "cmd", max_len=32).lower()
            if cmd not in ALLOWED_CMDS:
                raise AdapterValidationError("Unsupported entry command.")

            raw_mac = _require_clean_param(query, "mac", max_len=32)
            try:
                client_mac = normalize_mac(raw_mac)
            except ValueError as exc:
                raise AdapterValidationError("Invalid client MAC parameter.") from exc

            network = _require_clean_param(query, "network", max_len=64)
            if contains_raw_mac(network):
                raise AdapterValidationError("Invalid network parameter.")

            raw_ip = _require_clean_param(query, "ip", max_len=64)
            try:
                client_ip = str(ipaddress.ip_address(raw_ip))
            except ValueError as exc:
                raise AdapterValidationError("Invalid client IP parameter.") from exc

            raw_apmac = _require_clean_param(query, "apmac", max_len=32)
            try:
                normalized_apmac = normalize_mac(raw_apmac)
            except ValueError as exc:
                raise AdapterValidationError("Invalid AP MAC parameter.") from exc
            ap_mac_hash = hash_mac(
                normalized_apmac,
                self._mac_hash_salt,
                key_version=self._mac_hash_key_version,
            )

            site = _require_clean_param(query, "site", max_len=128)
            if contains_raw_mac(site):
                raise AdapterValidationError("Invalid site parameter.")

            post_value = _require_clean_param(query, "post", max_len=2048)
            if _WHITESPACE_RE.search(post_value) or contains_raw_mac(post_value):
                raise AdapterValidationError("Invalid grant post parameter.")

            raw_url = _require_clean_param(query, "url", max_len=2048)
            if _WHITESPACE_RE.search(raw_url):
                raise AdapterValidationError("Invalid redirect url parameter.")
            parsed_url = urlsplit(raw_url)
            if (
                parsed_url.scheme.lower() not in {"http", "https"}
                or not parsed_url.hostname
                or parsed_url.username is not None
                or parsed_url.password is not None
            ):
                raise AdapterValidationError("Invalid redirect url parameter.")
        except AdapterValidationError:
            logger.warning(
                "Rejected invalid AP22 portal entry request",
                extra={"vendor_code": HPE_INSTANT_ON_VENDOR_CODE},
            )
            raise

        # Strict whitelist: ignore unknown query params and never store raw url or raw apmac.
        return EntryContext(
            vendor_code=HPE_INSTANT_ON_VENDOR_CODE,
            ap_identifier=site,
            ssid=network,
            client_mac=client_mac,
            client_ip=client_ip,
            vendor_context={
                "cmd": cmd,
                "network": network,
                "site": site,
                "post": post_value,
                "ap_mac_hash": ap_mac_hash,
            },
        )

    def validate_grant_target(
        self, ctx: EntryContext, allowed_hosts: list[str]
    ) -> ValidatedGrantTarget:
        """Enforce HTTPS and allowlist membership for the AP22 grant target (INV-2)."""
        if ctx.vendor_code != HPE_INSTANT_ON_VENDOR_CODE:
            raise InvalidGrantTargetError("Entry context vendor mismatch.")
        raw_post = ctx.vendor_context.get("post", "").strip()
        if not raw_post:
            raise InvalidGrantTargetError("Grant target is missing.")

        if _HOSTNAME_RE.fullmatch(raw_post):
            candidate_url = f"https://{raw_post.lower()}{self._grant_path}"
        else:
            candidate_url = raw_post

        target = validate_https_grant_url(candidate_url, allowed_hosts)
        if target.url.port not in (None, 443):
            raise InvalidGrantTargetError("Grant target must use standard HTTPS port 443.")
        return target

    def build_grant_action(
        self, ctx: EntryContext, target: ValidatedGrantTarget, attempt_ref: str
    ) -> GrantAction:
        """Build HTML_FORM_POST action for HPE Cloud Auth (exact fields confirmed at CP1-17)."""
        if ctx.vendor_code != HPE_INSTANT_ON_VENDOR_CODE:
            raise AdapterValidationError("Entry context vendor mismatch.")
        ref = attempt_ref.strip()
        if not ref or _CONTROL_CHAR_RE.search(ref):
            raise AdapterValidationError("Invalid attempt reference.")

        if ":" in ref:
            user_part, password_part = ref.split(":", 1)
            user = user_part.strip()
            password = password_part.strip()
            if not user or not password:
                raise AdapterValidationError("Invalid attempt reference.")
        else:
            user = ref
            password = ref

        fields: dict[str, str] = {
            "cmd": "authenticate",
            "user": user,
            "password": password,
        }
        if ctx.redirect_after_connect is not None:
            redirect_url = ctx.redirect_after_connect
            if (
                not redirect_url.lower().startswith("https://")
                or _CONTROL_CHAR_RE.search(redirect_url)
                or _WHITESPACE_RE.search(redirect_url)
                or contains_raw_mac(redirect_url)
            ):
                raise AdapterValidationError("Invalid redirect_after_connect URL.")
            fields["url"] = redirect_url

        # Exact HTML_FORM_POST field names are verified live on AP22 during CP1-17.
        return GrantAction(
            method=GrantMethod.HTML_FORM_POST,
            target=target,
            fields=fields,
            radius_expected=True,
        )

    def build_decline_action(self, ctx: EntryContext) -> DeclineAction:
        """Return Fail-Closed decline action when user rejects portal terms."""
        if ctx.vendor_code != HPE_INSTANT_ON_VENDOR_CODE:
            raise AdapterValidationError("Entry context vendor mismatch.")
        return DeclineAction(message_key="portal.declined", retry_allowed=True)

    def extract_reconciliation_keys(self, ctx: EntryContext) -> ReconciliationKeys:
        """Extract hashed MAC and correlation keys for UTC +/-5s reconciliation (INV-4)."""
        if ctx.vendor_code != HPE_INSTANT_ON_VENDOR_CODE:
            raise AdapterValidationError("Entry context vendor mismatch.")
        client_mac_hash = hash_mac(
            ctx.client_mac,
            self._mac_hash_salt,
            key_version=self._mac_hash_key_version,
        )
        ap_mac_hash = ctx.vendor_context.get("ap_mac_hash") or None
        payload = (
            f"{HPE_INSTANT_ON_VENDOR_CODE}|{ctx.ap_identifier}|"
            f"{ap_mac_hash or ''}|{client_mac_hash}"
        )
        digest = hmac.new(
            self._mac_hash_salt,
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        correlation_key = f"{HPE_INSTANT_ON_VENDOR_CODE}:{ctx.ap_identifier}:{digest[:16]}"
        return ReconciliationKeys(
            correlation_key=correlation_key,
            client_mac_hash=client_mac_hash,
            ap_mac_hash=ap_mac_hash,
            acct_session_id=None,
        )


__all__ = [
    "ADAPTER_VERSION",
    "ALLOWED_CMDS",
    "DEFAULT_ALLOWED_GRANT_HOSTS",
    "DEFAULT_GRANT_PATH",
    "HPE_INSTANT_ON_VENDOR_CODE",
    "REQUIRED_ENTRY_PARAMS",
    "HpeInstantOnAdapter",
]
