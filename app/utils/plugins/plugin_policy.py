from __future__ import annotations

from app.types.permissions import PermissionRuleSource
from app.utils.settings.settings import SettingsLocations, get_settings_for_source


def is_plugin_blocked_by_policy(plugin_id: str, locations: SettingsLocations) -> bool:
    policy = get_settings_for_source(PermissionRuleSource.POLICY_SETTINGS, locations) or {}
    enabled = policy.get("enabledPlugins")
    return isinstance(enabled, dict) and enabled.get(plugin_id) is False


__all__ = ["is_plugin_blocked_by_policy"]
