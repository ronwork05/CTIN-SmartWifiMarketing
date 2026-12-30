"""VendorAdapter contract: Tier 1/Tier 2 protocol, DTOs and capability truth.

Implements Planning/04 §1–2 (ADR-003) and enforces INV-2, INV-3, INV-4, INV-5.
"""

from __future__ import annotations

import ipaddress
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from swm.adapters.errors import AdapterNotSupportedError, InvalidGrantTargetError
from swm.core.crypto import contains_raw_mac, normalize_mac

TIER1_METHODS: tuple[str, ...] = (
    "capabilities",
    "parse_entry_request",
    "validate_grant_target",
    "build_grant_action",
    "build_decline_action",
    "extract_reconciliation_keys",
)
TIER1_CAPABILITY_KEYS: tuple[str, ...] = (*TIER1_METHODS, "radius_auth", "radius_accounting")
TIER2_METHODS: tuple[str, ...] = (
    "discover",
    "provision",
    "readback",
    "disconnect_session",
    "apply_policy",
    "fetch_telemetry",
)
TIER2_CAPABILITY_KEYS: tuple[str, ...] = TIER2_METHODS

_VENDOR_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_HTTP_URL_ADAPTER: TypeAdapter[HttpUrl] = TypeAdapter(HttpUrl)


class CapabilityState(StrEnum):
    """Capability truth states (INV-3). UNKNOWN is treated as UNSUPPORTED."""

    SUPPORTED = "SUPPORTED"
    UNSUPPORTED = "UNSUPPORTED"
    UNKNOWN = "UNKNOWN"


class GrantMethod(StrEnum):
    """Supported grant mechanisms."""

    HTML_FORM_POST = "HTML_FORM_POST"
    HTTP_REDIRECT = "HTTP_REDIRECT"
    RADIUS_AUTH = "RADIUS_AUTH"


class AdapterCapabilityMatrix(BaseModel):
    """Capability Matrix published by each adapter (catalog layer)."""

    model_config = ConfigDict(frozen=True)

    vendor_code: str = Field(..., min_length=1, max_length=64)
    adapter_version: str = Field(..., min_length=1, max_length=64)
    tier1: dict[str, CapabilityState]
    tier2: dict[str, CapabilityState]
    grant_methods: list[GrantMethod] = Field(..., min_length=1)
    notes: str = ""

    @field_validator("vendor_code")
    @classmethod
    def _normalize_vendor_code(cls, value: str) -> str:
        code = value.strip().lower()
        if not _VENDOR_CODE_RE.fullmatch(code):
            raise ValueError("vendor_code must match ^[a-z0-9][a-z0-9_-]{0,63}$.")
        return code

    @field_validator("adapter_version")
    @classmethod
    def _strip_version(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("adapter_version must not be blank.")
        return stripped

    @model_validator(mode="after")
    def _validate_complete_keys(self) -> AdapterCapabilityMatrix:
        for label, actual, expected in (
            ("tier1", self.tier1, TIER1_CAPABILITY_KEYS),
            ("tier2", self.tier2, TIER2_CAPABILITY_KEYS),
        ):
            missing = sorted(set(expected) - set(actual))
            unexpected = sorted(set(actual) - set(expected))
            if missing or unexpected:
                raise ValueError(
                    f"{label} capability keys mismatch: missing={missing}, unexpected={unexpected}"
                )
        return self

    def state_of(self, capability: str) -> CapabilityState:
        """Return declared state; unknown capability names resolve to UNKNOWN."""
        if capability in self.tier1:
            return self.tier1[capability]
        if capability in self.tier2:
            return self.tier2[capability]
        return CapabilityState.UNKNOWN

    def is_supported(self, capability: str) -> bool:
        """True only for SUPPORTED (UNKNOWN is treated as UNSUPPORTED)."""
        return self.state_of(capability) == CapabilityState.SUPPORTED

    def effective_with(
        self,
        *,
        binding_overrides: Mapping[str, CapabilityState] | None = None,
        runtime_evidence: Mapping[str, CapabilityState] | None = None,
    ) -> AdapterCapabilityMatrix:
        """Effective capability = catalog ∩ binding ∩ runtime evidence (Planning/04 §1)."""
        layers = [layer for layer in (binding_overrides, runtime_evidence) if layer is not None]

        def combine(name: str, catalog: CapabilityState) -> CapabilityState:
            states = [catalog] + [layer[name] for layer in layers if name in layer]
            if CapabilityState.UNSUPPORTED in states:
                return CapabilityState.UNSUPPORTED
            if all(s == CapabilityState.SUPPORTED for s in states):
                return CapabilityState.SUPPORTED
            return CapabilityState.UNKNOWN

        return self.model_copy(
            update={
                "tier1": {k: combine(k, v) for k, v in self.tier1.items()},
                "tier2": {k: combine(k, v) for k, v in self.tier2.items()},
            }
        )


class EntryContext(BaseModel):
    """Result of parse_entry_request(); client_mac is in-memory only (INV-4)."""

    model_config = ConfigDict(frozen=True)

    vendor_code: str = Field(..., min_length=1, max_length=64)
    ap_identifier: str = Field(..., min_length=1, max_length=255)
    ssid: str | None = None
    client_mac: str = Field(..., min_length=1, repr=False)
    client_ip: str | None = None
    vendor_context: Mapping[str, str] = Field(default_factory=dict)
    redirect_after_connect: str | None = None

    @field_validator("redirect_after_connect")
    @classmethod
    def _validate_redirect_after_connect(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        if len(stripped) > 2048 or any(
            ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in stripped
        ):
            raise ValueError("redirect_after_connect must not contain whitespace or control chars.")
        if not stripped.lower().startswith("https://"):
            raise ValueError("redirect_after_connect must use https://.")
        try:
            url = _HTTP_URL_ADAPTER.validate_python(stripped)
        except ValidationError as exc:
            raise ValueError("redirect_after_connect must be a valid https:// URL.") from exc
        if url.scheme != "https" or url.username is not None or url.password is not None:
            raise ValueError("redirect_after_connect must use https:// without credentials.")
        if not url.host:
            raise ValueError("redirect_after_connect must include a hostname.")
        host_unwrapped = url.host.strip("[]")
        try:
            ipaddress.ip_address(host_unwrapped)
        except ValueError:
            pass
        else:
            raise ValueError("redirect_after_connect must use a domain name, not an IP address.")
        return stripped

    @field_validator("vendor_code")
    @classmethod
    def _normalize_vendor_code(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("ap_identifier")
    @classmethod
    def _strip_ap_identifier(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("ap_identifier must not be blank.")
        return stripped

    @field_validator("client_mac")
    @classmethod
    def _normalize_client_mac(cls, value: str) -> str:
        return normalize_mac(value)

    @field_validator("vendor_context")
    @classmethod
    def _copy_vendor_context(cls, value: Mapping[str, str]) -> Mapping[str, str]:
        return dict(value)


class ValidatedGrantTarget(BaseModel):
    """https target whose host is in the allowlist (INV-2)."""

    model_config = ConfigDict(frozen=True)

    host: str = Field(..., min_length=1, max_length=255)
    url: HttpUrl

    @field_validator("host")
    @classmethod
    def _normalize_host(cls, value: str) -> str:
        return value.strip().lower()

    @model_validator(mode="after")
    def _enforce_https_and_host(self) -> ValidatedGrantTarget:
        if self.url.scheme != "https":
            raise ValueError("Grant target must use https.")
        if self.url.username is not None or self.url.password is not None:
            raise ValueError("Grant target must not embed credentials.")
        if self.url.host is None or self.url.host.lower() != self.host:
            raise ValueError("Grant target host does not match url host.")
        return self


class GrantAction(BaseModel):
    """Result of build_grant_action()."""

    model_config = ConfigDict(frozen=True)

    method: GrantMethod
    target: ValidatedGrantTarget
    fields: dict[str, str] = Field(default_factory=dict, repr=False)
    radius_expected: bool = False


class DeclineAction(BaseModel):
    """Result of build_decline_action()."""

    model_config = ConfigDict(frozen=True)

    message_key: str = Field(..., min_length=1, max_length=128)
    retry_allowed: bool

    @field_validator("message_key")
    @classmethod
    def _strip_message_key(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("message_key must not be blank.")
        return stripped


class ReconciliationKeys(BaseModel):
    """Keys for reconciliation; MACs must already be hashed (INV-4)."""

    model_config = ConfigDict(frozen=True)

    correlation_key: str = Field(..., min_length=1, max_length=255)
    client_mac_hash: str = Field(..., min_length=1, max_length=255)
    ap_mac_hash: str | None = None
    acct_session_id: str | None = None

    @field_validator("client_mac_hash", "ap_mac_hash")
    @classmethod
    def _reject_raw_mac(cls, value: str | None) -> str | None:
        if value is not None and contains_raw_mac(value):
            raise ValueError("Raw MAC address is not allowed; provide a hash.")
        return value


def validate_https_grant_url(raw_url: str, allowed_hosts: Sequence[str]) -> ValidatedGrantTarget:
    """Fail-Closed validation of a grant URL against the host allowlist (INV-2)."""
    allowed = {h.strip().lower() for h in allowed_hosts if h and h.strip()}
    if not allowed:
        raise InvalidGrantTargetError("Grant host allowlist is empty.")
    candidate = (raw_url or "").strip()
    if not candidate:
        raise InvalidGrantTargetError("Grant target URL is empty.")
    if not candidate.lower().startswith("https://"):
        raise InvalidGrantTargetError("Grant target must use https.")
    try:
        url = _HTTP_URL_ADAPTER.validate_python(candidate)
    except ValidationError as exc:
        raise InvalidGrantTargetError("Grant target URL is malformed.") from exc
    if url.username is not None or url.password is not None:
        raise InvalidGrantTargetError("Grant target must not embed credentials.")
    host = (url.host or "").lower()
    if not host or host not in allowed:
        raise InvalidGrantTargetError("Grant target host is not in the allowlist.")
    return ValidatedGrantTarget(host=host, url=url)


@runtime_checkable
class VendorAdapter(Protocol):
    """Vendor-agnostic adapter contract (Planning/04 §2)."""

    # Tier 1 (mandatory)
    def capabilities(self) -> AdapterCapabilityMatrix: ...

    def parse_entry_request(
        self, query: Mapping[str, str], headers: Mapping[str, str]
    ) -> EntryContext: ...

    def validate_grant_target(
        self, ctx: EntryContext, allowed_hosts: list[str]
    ) -> ValidatedGrantTarget: ...

    def build_grant_action(
        self, ctx: EntryContext, target: ValidatedGrantTarget, attempt_ref: str
    ) -> GrantAction: ...

    def build_decline_action(self, ctx: EntryContext) -> DeclineAction: ...

    def extract_reconciliation_keys(self, ctx: EntryContext) -> ReconciliationKeys: ...

    # Tier 2 (optional; default raise AdapterNotSupportedError)
    def discover(self, profile_ref: str) -> list[dict[str, Any]]: ...

    def provision(
        self, ap_id: str, desired: dict[str, Any], idempotency_key: str
    ) -> dict[str, Any]: ...

    def readback(self, ap_id: str) -> dict[str, Any]: ...

    def disconnect_session(self, session_ref: str, idempotency_key: str) -> dict[str, Any]: ...

    def apply_policy(
        self, session_ref: str, policy: dict[str, Any], idempotency_key: str
    ) -> dict[str, Any]: ...

    def fetch_telemetry(self, ap_id: str) -> dict[str, Any]: ...


def invoke_tier2(adapter: VendorAdapter, operation: str, /, *args: Any, **kwargs: Any) -> Any:
    """Invoke a Tier 2 op only if SUPPORTED; never call otherwise (INV-3)."""
    matrix = adapter.capabilities()
    if operation not in TIER2_METHODS:
        raise AdapterNotSupportedError(
            vendor_code=matrix.vendor_code,
            operation=operation,
            capability_state=CapabilityState.UNKNOWN.value,
        )
    state = matrix.state_of(operation)
    if state != CapabilityState.SUPPORTED:
        raise AdapterNotSupportedError(
            vendor_code=matrix.vendor_code, operation=operation, capability_state=state.value
        )
    return getattr(adapter, operation)(*args, **kwargs)


class BaseVendorAdapter(ABC):
    """Convenience base: Tier 1 abstract, Tier 2 fail-closed by default."""

    @property
    def vendor_code(self) -> str:
        return self.capabilities().vendor_code

    def require_supported(self, operation: str) -> None:
        """Raise AdapterNotSupportedError unless the capability is SUPPORTED."""
        matrix = self.capabilities()
        state = matrix.state_of(operation)
        if state != CapabilityState.SUPPORTED:
            raise AdapterNotSupportedError(
                vendor_code=matrix.vendor_code, operation=operation, capability_state=state.value
            )

    def _not_implemented(self, operation: str) -> AdapterNotSupportedError:
        matrix = self.capabilities()
        return AdapterNotSupportedError(
            vendor_code=matrix.vendor_code,
            operation=operation,
            capability_state=matrix.state_of(operation).value,
        )

    # Tier 1
    @abstractmethod
    def capabilities(self) -> AdapterCapabilityMatrix: ...

    @abstractmethod
    def parse_entry_request(
        self, query: Mapping[str, str], headers: Mapping[str, str]
    ) -> EntryContext: ...

    @abstractmethod
    def validate_grant_target(
        self, ctx: EntryContext, allowed_hosts: list[str]
    ) -> ValidatedGrantTarget: ...

    @abstractmethod
    def build_grant_action(
        self, ctx: EntryContext, target: ValidatedGrantTarget, attempt_ref: str
    ) -> GrantAction: ...

    @abstractmethod
    def build_decline_action(self, ctx: EntryContext) -> DeclineAction: ...

    @abstractmethod
    def extract_reconciliation_keys(self, ctx: EntryContext) -> ReconciliationKeys: ...

    # Tier 2 defaults
    def discover(self, profile_ref: str) -> list[dict[str, Any]]:
        raise self._not_implemented("discover")

    def provision(
        self, ap_id: str, desired: dict[str, Any], idempotency_key: str
    ) -> dict[str, Any]:
        raise self._not_implemented("provision")

    def readback(self, ap_id: str) -> dict[str, Any]:
        raise self._not_implemented("readback")

    def disconnect_session(self, session_ref: str, idempotency_key: str) -> dict[str, Any]:
        raise self._not_implemented("disconnect_session")

    def apply_policy(
        self, session_ref: str, policy: dict[str, Any], idempotency_key: str
    ) -> dict[str, Any]:
        raise self._not_implemented("apply_policy")

    def fetch_telemetry(self, ap_id: str) -> dict[str, Any]:
        raise self._not_implemented("fetch_telemetry")


__all__ = [
    "TIER1_CAPABILITY_KEYS",
    "TIER1_METHODS",
    "TIER2_CAPABILITY_KEYS",
    "TIER2_METHODS",
    "AdapterCapabilityMatrix",
    "BaseVendorAdapter",
    "CapabilityState",
    "DeclineAction",
    "EntryContext",
    "GrantAction",
    "GrantMethod",
    "ReconciliationKeys",
    "ValidatedGrantTarget",
    "VendorAdapter",
    "invoke_tier2",
    "validate_https_grant_url",
]
