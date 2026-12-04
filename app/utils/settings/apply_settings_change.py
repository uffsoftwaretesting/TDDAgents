from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from app.state.app_state_store import AppState
from app.types.permissions import PermissionRuleSource
from app.utils.debug import log_for_debugging
from app.utils.hooks.hooks_config_snapshot import update_hooks_config_snapshot
from app.utils.permissions.dangerous_patterns import strip_dangerous_permissions
from app.utils.permissions.permission_setup import create_disabled_bypass_permissions_context
from app.utils.permissions.permission_update import sync_permission_rules_from_disk
from app.utils.settings.settings import (
    SettingsLocations,
    get_initial_settings,
    is_bypass_permissions_mode_disabled,
    load_all_permission_rules_from_disk,
)


def apply_settings_change(
    source: PermissionRuleSource,
    set_app_state: Callable[[Callable[[AppState], AppState]], Any],
    locations: SettingsLocations,
    hook_dispatcher: Any = None,
) -> None:
    new_settings = get_initial_settings(locations)
    log_for_debugging(f"Settings changed from {source}, updating app state")
    updated_rules = load_all_permission_rules_from_disk(locations)
    if hook_dispatcher is not None:
        update_hooks_config_snapshot(hook_dispatcher)

    def update(prev: AppState) -> AppState:
        context = sync_permission_rules_from_disk(prev.tool_permission_context, updated_rules, locations)
        context = strip_dangerous_permissions(context)
        if context.is_bypass_permissions_mode_available and is_bypass_permissions_mode_disabled(new_settings):
            context = create_disabled_bypass_permissions_context(context)
        return replace(prev, tool_permission_context=context)

    set_app_state(update)


__all__ = ["apply_settings_change"]
