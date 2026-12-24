"""Mock VendorAdapter (`mock`, CP1-07) — strictly Dev/CI only.

Implements Planning/04 §4: simulates Tier 1, declares Tier 2 UNSUPPORTED,
and fails closed outside `dev`/`ci` environments.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import re
from collections.abc import Mapping

from swm.adapters.base import (
    TIER1_CAPABILITY_KEYS,
    TIER2_CAPABILITY_KEYS,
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
from swm.adapters.errors import (
    AdapterValidationError,
    InvalidGrantTargetError,
    MockAdapterDisallowedError,
)
from swm.adapters.registry import DEV_LIKE_ENVS, MOCK_VENDOR_CODE
from swm.config import AppEnv, Settings
from swm.core.crypto import hash_mac, normalize_mac

logger = logging.getLogger(__name__)

ADAPTER_VERSION = "0.1.0"
DEFAULT_ALLOWED_GRANT_HOSTS: tuple[str, ...] = ("mock-grant.swm.local",)
_DEV_ONLY_MOCK_SALT = "swm-mock-adapter-dev-ci-only-salt-32bytes"

_MIN_SALT_BYTES = 16
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s")
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_RAW_MAC_SUBSTRING_RE = re.compile(
    r"(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}"
    r"|(?:[0-9a-fA-F]{4}\.){2}[0-9a-fA-F]{4}"
    r"|(?<![0-9a-fA-F])[0-9a-fA-F]{12}(?![0-9a-fA-F])"
)
_SUPPORTED_MOCK_GRANT_METHODS = frozenset({GrantMethod.HTML_FORM_POST, GrantMethod.HTTP_REDIRECT})


def _contains_raw_mac(value: str) -> bool:
    return bool(_RAW_MAC_SUBSTRING_RE.search(_UUID_RE.sub("", value)))


def _resolve_dev_ci_env(env: AppEnv | str) -> AppEnv:
    if isinstance(env, AppEnv):
        resolved = env
    else:
        try:
            resolved = AppEnv(env.strip().lower())
        except ValueError as exc:
            raise MockAdapterDisallowedError() from exc
    if resolved not in DEV_LIKE_ENVS:
        raise MockAdapterDisallowedError()
    return resolved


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


class MockAdapter(BaseVendorAdapter):
    """Dev/CI-only mock adapter for automated tests and local portal UI development."""

    def __init__(
        self,
        *,
        env: AppEnv | str = AppEnv.PRODUCTION,
        mac_hash_salt: str | bytes = _DEV_ONLY_MOCK_SALT,
        mac_hash_key_version: str = "v1",
        default_grant_method: GrantMethod = GrantMethod.HTML_FORM_POST,
    ) -> None:
        self._env: AppEnv = _resolve_dev_ci_env(env)
        self._mac_hash_salt: bytes = _validate_salt(mac_hash_salt)
        self._mac_hash_key_version: str = _validate_key_version(mac_hash_key_version)
        if default_grant_method not in _SUPPORTED_MOCK_GRANT_METHODS:
            raise ValueError("Unsupported default_grant_method for MockAdapter.")
        self._default_grant_method: GrantMethod = default_grant_method

    @classmethod
    def from_settings(cls, settings: Settings) -> MockAdapter:
        """Instantiate MockAdapter only when ENV is dev/ci and allow_mock_adapter is True."""
        if not settings.is_dev_like or not settings.allow_mock_adapter:
            raise MockAdapterDisallowedError()
        return cls(
            env=settings.env,
            mac_hash_salt=settings.mac_hash_pepper.get_secret_value(),
            mac_hash_key_version=settings.mac_hash_key_version,
        )

    @property
    def env(self) -> AppEnv:
        """Return the validated Dev/CI environment this mock adapter was created for."""
        return self._env

    def capabilities(self) -> AdapterCapabilityMatrix:
        """Publish mock capabilities: Tier 1 SUPPORTED, Tier 2 UNSUPPORTED (Planning/04 §4)."""
        return AdapterCapabilityMatrix(
            vendor_code=MOCK_VENDOR_CODE,
            adapter_version=ADAPTER_VERSION,
            tier1=dict.fromkeys(TIER1_CAPABILITY_KEYS, CapabilityState.SUPPORTED),
            tier2=dict.fromkeys(TIER2_CAPABILITY_KEYS, CapabilityState.UNSUPPORTED),
            grant_methods=[GrantMethod.HTML_FORM_POST, GrantMethod.HTTP_REDIRECT],
            notes=(
                "Dev/CI-only mock adapter (Planning/04 §4). Blocked outside dev/ci; "
                "never counts toward Checkpoint hardware gates."
            ),
        )

    def parse_entry_request(
        self, query: Mapping[str, str], headers: Mapping[str, str]
    ) -> EntryContext:
        """Parse synthetic Dev/CI entry parameters without storing raw MACs."""
        _ = headers
        try:
            raw_ap = query.get("ap")
            if raw_ap is None:
                raise AdapterValidationError("Missing required entry parameter 'ap'.")
            ap_identifier = raw_ap.strip()
            if (
                not ap_identifier
                or len(ap_identifier) > 128
                or _CONTROL_CHAR_RE.search(ap_identifier)
                or _contains_raw_mac(ap_identifier)
            ):
                raise AdapterValidationError("Invalid entry parameter 'ap'.")

            raw_mac = query.get("mac")
            if raw_mac is None or not raw_mac.strip() or _CONTROL_CHAR_RE.search(raw_mac):
                raise AdapterValidationError("Missing or invalid entry parameter 'mac'.")
            try:
                client_mac = normalize_mac(raw_mac)
            except ValueError as exc:
                raise AdapterValidationError("Invalid client MAC parameter.") from exc

            raw_grant = query.get("grant")
            if raw_grant is None:
                raise AdapterValidationError("Missing required entry parameter 'grant'.")
            grant_url = raw_grant.strip()
            if (
                not grant_url
                or len(grant_url) > 2048
                or _CONTROL_CHAR_RE.search(grant_url)
                or _WHITESPACE_RE.search(grant_url)
                or _contains_raw_mac(grant_url)
            ):
                raise AdapterValidationError("Invalid entry parameter 'grant'.")

            ssid: str | None = None
            raw_ssid = query.get("ssid")
            if raw_ssid is not None:
                stripped_ssid = raw_ssid.strip()
                if stripped_ssid:
                    if (
                        len(stripped_ssid) > 64
                        or _CONTROL_CHAR_RE.search(stripped_ssid)
                        or _contains_raw_mac(stripped_ssid)
                    ):
                        raise AdapterValidationError("Invalid entry parameter 'ssid'.")
                    ssid = stripped_ssid

            client_ip: str | None = None
            raw_ip = query.get("ip")
            if raw_ip is not None:
                stripped_ip = raw_ip.strip()
                if stripped_ip:
                    if _CONTROL_CHAR_RE.search(stripped_ip):
                        raise AdapterValidationError("Invalid entry parameter 'ip'.")
                    try:
                        client_ip = str(ipaddress.ip_address(stripped_ip))
                    except ValueError as exc:
                        raise AdapterValidationError("Invalid client IP parameter.") from exc

            vendor_context: dict[str, str] = {"grant": grant_url}

            raw_apmac = query.get("apmac")
            if raw_apmac is not None:
                stripped_apmac = raw_apmac.strip()
                if stripped_apmac:
                    try:
                        normalized_apmac = normalize_mac(stripped_apmac)
                    except ValueError as exc:
                        raise AdapterValidationError("Invalid AP MAC parameter.") from exc
                    vendor_context["ap_mac_hash"] = hash_mac(
                        normalized_apmac,
                        self._mac_hash_salt,
                        key_version=self._mac_hash_key_version,
                    )

            raw_acct = query.get("acct_session_id")
            if raw_acct is not None:
                stripped_acct = raw_acct.strip()
                if stripped_acct:
                    if (
                        len(stripped_acct) > 128
                        or _CONTROL_CHAR_RE.search(stripped_acct)
                        or _contains_raw_mac(stripped_acct)
                    ):
                        raise AdapterValidationError("Invalid entry parameter 'acct_session_id'.")
                    vendor_context["acct_session_id"] = stripped_acct
        except AdapterValidationError:
            logger.warning(
                "Rejected invalid mock portal entry request",
                extra={"vendor_code": MOCK_VENDOR_CODE},
            )
            raise

        return EntryContext(
            vendor_code=MOCK_VENDOR_CODE,
            ap_identifier=ap_identifier,
            ssid=ssid,
            client_mac=client_mac,
            client_ip=client_ip,
            vendor_context=vendor_context,
        )

    def validate_grant_target(
        self, ctx: EntryContext, allowed_hosts: list[str]
    ) -> ValidatedGrantTarget:
        """Validate HTTPS grant target against the caller-provided allowlist (INV-2)."""
        if ctx.vendor_code != MOCK_VENDOR_CODE:
            raise InvalidGrantTargetError("Entry context vendor mismatch.")
        return validate_https_grant_url(ctx.vendor_context.get("grant", ""), allowed_hosts)

    def build_grant_action(
        self, ctx: EntryContext, target: ValidatedGrantTarget, attempt_ref: str
    ) -> GrantAction:
        """Build synthetic grant action for Dev/CI flows."""
        if ctx.vendor_code != MOCK_VENDOR_CODE:
            raise AdapterValidationError("Entry context vendor mismatch.")
        ref = attempt_ref.strip()
        if not ref or _CONTROL_CHAR_RE.search(ref):
            raise AdapterValidationError("Invalid attempt reference.")
        return GrantAction(
            method=self._default_grant_method,
            target=target,
            fields={"attempt_ref": ref, "grant_mode": "mock_dev_ci"},
            radius_expected=False,
        )

    def build_decline_action(self, ctx: EntryContext) -> DeclineAction:
        """Return decline action for Dev/CI flows."""
        if ctx.vendor_code != MOCK_VENDOR_CODE:
            raise AdapterValidationError("Entry context vendor mismatch.")
        return DeclineAction(message_key="portal.declined", retry_allowed=True)

    def extract_reconciliation_keys(self, ctx: EntryContext) -> ReconciliationKeys:
        """Extract hashed MAC and correlation keys for Dev/CI tests (INV-4)."""
        if ctx.vendor_code != MOCK_VENDOR_CODE:
            raise AdapterValidationError("Entry context vendor mismatch.")
        client_mac_hash = hash_mac(
            ctx.client_mac,
            self._mac_hash_salt,
            key_version=self._mac_hash_key_version,
        )
        ap_mac_hash = ctx.vendor_context.get("ap_mac_hash") or None
        acct_session_id = ctx.vendor_context.get("acct_session_id") or None
        payload = f"{MOCK_VENDOR_CODE}|{ctx.ap_identifier}|{ap_mac_hash or ''}|{client_mac_hash}"
        digest = hmac.new(
            self._mac_hash_salt,
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        correlation_key = f"{MOCK_VENDOR_CODE}:{ctx.ap_identifier}:{digest[:16]}"
        return ReconciliationKeys(
            correlation_key=correlation_key,
            client_mac_hash=client_mac_hash,
            ap_mac_hash=ap_mac_hash,
            acct_session_id=acct_session_id,
        )


__all__ = [
    "ADAPTER_VERSION",
    "DEFAULT_ALLOWED_GRANT_HOSTS",
    "MockAdapter",
]
