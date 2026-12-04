from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.schemas.hooks import HookMatcher, parse_hooks_settings
from app.types.permissions import PermissionRuleSource
from app.utils.settings.settings import (
    SettingsLocations,
    get_settings_for_source,
    load_settings,
)


def is_restricted_to_plugin_only(policy: Mapping[str, Any] | None, surface: str) -> bool:
    value = (policy or {}).get("strictPluginOnlyCustomization")
    if value is True:
        return True
    if isinstance(value, list):
        return surface in value
    return False


def get_hooks_from_allowed_sources(
    policy: Mapping[str, Any] | None, merged: Mapping[str, Any]
) -> Any:
    policy = policy or {}
    if policy.get("disableAllHooks") is True:
        return {}
    if policy.get("allowManagedHooksOnly") is True:
        return policy.get("hooks") or {}
    if is_restricted_to_plugin_only(policy, "hooks"):
        return policy.get("hooks") or {}
    if merged.get("disableAllHooks") is True:
        return policy.get("hooks") or {}
    return merged.get("hooks") or {}


def should_allow_managed_hooks_only(policy: Mapping[str, Any] | None, merged: Mapping[str, Any]) -> bool:
    policy = policy or {}
    if policy.get("allowManagedHooksOnly") is True:
        return True
    return merged.get("disableAllHooks") is True and policy.get("disableAllHooks") is not True


def should_disable_all_hooks_including_managed(policy: Mapping[str, Any] | None) -> bool:
    return (policy or {}).get("disableAllHooks") is True


@dataclass(frozen=True, slots=True)
class HooksConfigSnapshot:
    hooks: Mapping[str, tuple[HookMatcher, ...]] = field(default_factory=dict)
    managed_only: bool = False
    disable_all: bool = False

    def matchers_for(self, event: str) -> tuple[HookMatcher, ...]:
        return tuple(self.hooks.get(event, ()))

    def has_hook_for_event(self, event: str) -> bool:
        return len(self.hooks.get(event, ())) > 0


def capture_hooks_config_snapshot(locations: SettingsLocations) -> HooksConfigSnapshot:
    policy = get_settings_for_source(PermissionRuleSource.POLICY_SETTINGS, locations)
    merged = load_settings(locations)
    raw = get_hooks_from_allowed_sources(policy, merged)
    return HooksConfigSnapshot(
        hooks=parse_hooks_settings(raw, origin="settings"),
        managed_only=should_allow_managed_hooks_only(policy, merged),
        disable_all=should_disable_all_hooks_including_managed(policy),
    )


def update_hooks_config_snapshot(dispatcher: Any) -> None:
    locations = getattr(dispatcher, "settings_locations", None)
    if isinstance(locations, SettingsLocations):
        dispatcher.snapshot = capture_hooks_config_snapshot(locations)


__all__ = [
    "HooksConfigSnapshot",
    "capture_hooks_config_snapshot",
    "get_hooks_from_allowed_sources",
    "is_restricted_to_plugin_only",
    "should_allow_managed_hooks_only",
    "should_disable_all_hooks_including_managed",
    "update_hooks_config_snapshot",
]
