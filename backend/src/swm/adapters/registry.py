"""AdapterRegistry: vendor_code -> adapter lookup with zero vendor branching (INV-5).

`mock` is blocked outside dev/ci (Planning/04 §4).
"""

from __future__ import annotations

from swm.adapters.base import AdapterCapabilityMatrix, VendorAdapter
from swm.adapters.errors import (
    AdapterNotFoundError,
    AdapterRegistrationError,
    MockAdapterDisallowedError,
)
from swm.config import AppEnv, Settings

MOCK_VENDOR_CODE = "mock"
DEV_LIKE_ENVS: frozenset[AppEnv] = frozenset({AppEnv.DEV, AppEnv.CI})


def _normalize(vendor_code: str) -> str:
    return vendor_code.strip().lower()


class AdapterRegistry:
    """Registry selecting adapters by `access_points.vendor_code`."""

    def __init__(
        self,
        *,
        env: AppEnv | str = AppEnv.PRODUCTION,
        allow_mock: bool | None = None,
        dev_only_vendors: frozenset[str] = frozenset({MOCK_VENDOR_CODE}),
    ) -> None:
        if isinstance(env, str) and not isinstance(env, AppEnv):
            try:
                resolved = AppEnv(env.strip().lower())
            except ValueError as exc:
                raise AdapterRegistrationError("Unknown environment for adapter registry.") from exc
        else:
            resolved = AppEnv(env)
        self._env: AppEnv = resolved
        dev_like = resolved in DEV_LIKE_ENVS
        effective_allow_mock = dev_like if allow_mock is None else allow_mock
        if effective_allow_mock and not dev_like:
            raise MockAdapterDisallowedError()
        self._allow_mock: bool = effective_allow_mock
        self._dev_only_vendors: frozenset[str] = frozenset(_normalize(v) for v in dev_only_vendors)
        self._adapters: dict[str, VendorAdapter] = {}

    @classmethod
    def from_settings(cls, settings: Settings) -> AdapterRegistry:
        return cls(env=settings.env, allow_mock=settings.allow_mock_adapter)

    @property
    def env(self) -> AppEnv:
        return self._env

    @property
    def allow_mock(self) -> bool:
        return self._allow_mock

    def _is_blocked(self, vendor_code: str) -> bool:
        return vendor_code in self._dev_only_vendors and (
            self._env not in DEV_LIKE_ENVS or not self._allow_mock
        )

    def _assert_vendor_allowed(self, vendor_code: str) -> None:
        if self._is_blocked(vendor_code):
            raise MockAdapterDisallowedError()

    def register(self, adapter: VendorAdapter, *, replace: bool = False) -> None:
        if not isinstance(adapter, VendorAdapter):
            raise AdapterRegistrationError("Object does not satisfy the VendorAdapter contract.")
        code = _normalize(adapter.capabilities().vendor_code)
        self._assert_vendor_allowed(code)
        if code in self._adapters and not replace:
            raise AdapterRegistrationError(f"Adapter '{code}' is already registered.")
        self._adapters[code] = adapter

    def get(self, vendor_code: str) -> VendorAdapter:
        code = _normalize(vendor_code)
        self._assert_vendor_allowed(code)
        adapter = self._adapters.get(code)
        if adapter is None:
            raise AdapterNotFoundError(f"No vendor adapter registered for '{code}'.")
        return adapter

    def has(self, vendor_code: str) -> bool:
        code = _normalize(vendor_code)
        if self._is_blocked(code):
            return False
        return code in self._adapters

    def unregister(self, vendor_code: str) -> None:
        code = _normalize(vendor_code)
        if code not in self._adapters:
            raise AdapterNotFoundError(f"No vendor adapter registered for '{code}'.")
        del self._adapters[code]

    def list_vendor_codes(self) -> tuple[str, ...]:
        return tuple(sorted(self._adapters))

    def list_capabilities(self) -> dict[str, AdapterCapabilityMatrix]:
        return {code: adapter.capabilities() for code, adapter in sorted(self._adapters.items())}

    def assert_environment_policy(self) -> None:
        """Raise if a dev-only adapter is enabled/present where policy forbids it."""
        dev_like = self._env in DEV_LIKE_ENVS
        if self._allow_mock and not dev_like:
            raise MockAdapterDisallowedError()
        if not (dev_like and self._allow_mock) and any(
            code in self._dev_only_vendors for code in self._adapters
        ):
            raise MockAdapterDisallowedError()


def build_default_registry(settings: Settings) -> AdapterRegistry:
    """Register production adapters and (dev/ci only) MockAdapter inside ``adapters/`` (INV-5)."""
    from swm.adapters.hpe_instant_on import HpeInstantOnAdapter
    from swm.adapters.mock import MockAdapter

    registry = AdapterRegistry.from_settings(settings)
    registry.register(HpeInstantOnAdapter.from_settings(settings))
    if settings.is_dev_like and settings.allow_mock_adapter:
        registry.register(MockAdapter.from_settings(settings))
    registry.assert_environment_policy()
    return registry


__all__ = ["DEV_LIKE_ENVS", "MOCK_VENDOR_CODE", "AdapterRegistry", "build_default_registry"]
