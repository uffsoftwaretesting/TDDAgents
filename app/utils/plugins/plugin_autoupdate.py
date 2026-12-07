from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from typing import Protocol

from app.utils.tddagentsmd import is_env_truthy
from app.utils.plugins.installed_plugins_manager import (
    get_pending_updates_details,
    has_pending_updates,
    is_installation_relevant_to_current_project,
    load_installed_plugins_from_disk,
)
from app.utils.plugins.marketplace_manager import (
    get_declared_marketplaces,
    load_known_marketplaces_config,
    refresh_marketplace,
)
from app.utils.plugins.plugin_identifier import parse_plugin_identifier
from app.utils.plugins.schemas import PluginInstallationEntry, is_marketplace_auto_update
from app.utils.settings.settings import SettingsLocations

logger = logging.getLogger("TDDOrchestrator.Plugins")

DISABLE_AUTOUPDATER_ENV = "DISABLE_AUTOUPDATER"
FORCE_AUTOUPDATE_PLUGINS_ENV = "FORCE_AUTOUPDATE_PLUGINS"
DISABLE_NONESSENTIAL_TRAFFIC_ENV = "TDDAGENTS_DISABLE_NONESSENTIAL_TRAFFIC"

PluginAutoUpdateCallback = Callable[[list[str]], None]


class PluginOperationResult(Protocol):
    @property
    def success(self) -> bool: ...

    @property
    def already_up_to_date(self) -> bool | None: ...

    @property
    def old_version(self) -> str | None: ...

    @property
    def new_version(self) -> str | None: ...

    @property
    def message(self) -> str: ...


UpdatePluginOp = Callable[[str, str], Awaitable[PluginOperationResult]]


def _default_update_plugin_op(locations: SettingsLocations) -> UpdatePluginOp:
    from app.services.plugins.plugin_operations import update_plugin_op

    async def update(plugin_id: str, scope: str) -> PluginOperationResult:
        return await update_plugin_op(plugin_id, scope, locations=locations)

    return update


_plugin_update_callback: PluginAutoUpdateCallback | None = None
_pending_notification: list[str] | None = None


def get_essential_traffic_only_reason() -> str | None:
    return DISABLE_NONESSENTIAL_TRAFFIC_ENV if os.environ.get(DISABLE_NONESSENTIAL_TRAFFIC_ENV) else None


def should_skip_plugin_autoupdate() -> bool:
    disabled = is_env_truthy(os.environ.get(DISABLE_AUTOUPDATER_ENV)) or get_essential_traffic_only_reason() is not None
    return disabled and not is_env_truthy(os.environ.get(FORCE_AUTOUPDATE_PLUGINS_ENV))


def on_plugins_auto_updated(callback: PluginAutoUpdateCallback) -> Callable[[], None]:
    global _plugin_update_callback, _pending_notification
    _plugin_update_callback = callback
    if _pending_notification:
        callback(_pending_notification)
        _pending_notification = None

    def unregister() -> None:
        global _plugin_update_callback
        _plugin_update_callback = None

    return unregister


def get_auto_updated_plugin_names() -> list[str]:
    if not has_pending_updates():
        return []
    return [parse_plugin_identifier(d.plugin_id).name for d in get_pending_updates_details()]


async def _get_auto_update_enabled_marketplaces(locations: SettingsLocations) -> set[str]:
    config = await load_known_marketplaces_config()
    declared = get_declared_marketplaces(locations)
    enabled: set[str] = set()
    for name, entry in config.items():
        declaration = declared.get(name)
        declared_auto_update = declaration.get("autoUpdate") if declaration is not None else None
        auto_update = declared_auto_update if declared_auto_update is not None else is_marketplace_auto_update(
            name, entry)
        if auto_update:
            enabled.add(name.lower())
    return enabled


async def _update_plugin(
    plugin_id: str, installations: list[PluginInstallationEntry], update_plugin_op: UpdatePluginOp
) -> str | None:
    was_updated = False
    for installation in installations:
        try:
            result = await update_plugin_op(plugin_id, installation["scope"])
        except Exception as exc:
            logger.warning("Plugin autoupdate: error updating %s: %s", plugin_id, exc)
            continue
        if result.success and not result.already_up_to_date:
            was_updated = True
            logger.debug("Plugin autoupdate: updated %s from %s to %s", plugin_id, result.old_version,
                         result.new_version)
        elif not result.already_up_to_date:
            logger.warning("Plugin autoupdate: failed to update %s: %s", plugin_id, result.message)
    return plugin_id if was_updated else None


async def update_plugins_for_marketplaces(
    marketplace_names: set[str], locations: SettingsLocations, *, update_plugin_op: UpdatePluginOp | None = None
) -> list[str]:
    update_op = update_plugin_op if update_plugin_op is not None else _default_update_plugin_op(locations)
    installed_plugins = load_installed_plugins_from_disk()
    plugin_ids = list(installed_plugins["plugins"])
    if not plugin_ids:
        return []

    async def one(plugin_id: str) -> str | None:
        marketplace = parse_plugin_identifier(plugin_id).marketplace
        if not marketplace or marketplace.lower() not in marketplace_names:
            return None
        installations = installed_plugins["plugins"].get(plugin_id) or []
        relevant = [i for i in installations if is_installation_relevant_to_current_project(i, locations)]
        if not relevant:
            return None
        return await _update_plugin(plugin_id, relevant, update_op)

    results = await asyncio.gather(*(one(p) for p in plugin_ids), return_exceptions=True)
    return [r for r in results if isinstance(r, str)]


async def _auto_update(locations: SettingsLocations, update_plugin_op: UpdatePluginOp | None) -> None:
    global _pending_notification
    if should_skip_plugin_autoupdate():
        logger.debug("Plugin autoupdate: skipped (auto-updater disabled)")
        return
    try:
        enabled = await _get_auto_update_enabled_marketplaces(locations)
        if not enabled:
            return

        async def refresh(name: str) -> None:
            try:
                await refresh_marketplace(name, None, disable_credential_helper=True)
            except Exception as exc:
                logger.warning("Plugin autoupdate: failed to refresh marketplace %s: %s", name, exc)

        refresh_results = await asyncio.gather(*(refresh(n) for n in sorted(enabled)), return_exceptions=True)
        failures = [r for r in refresh_results if isinstance(r, BaseException)]
        if failures:
            logger.warning("Plugin autoupdate: %d marketplace refresh(es) failed", len(failures))
        logger.debug("Plugin autoupdate: checking installed plugins")
        updated = await update_plugins_for_marketplaces(enabled, locations, update_plugin_op=update_plugin_op)
        if updated:
            if _plugin_update_callback is not None:
                _plugin_update_callback(updated)
            else:
                _pending_notification = updated
    except Exception as exc:
        logger.error("Plugin autoupdate failed: %s", exc)


def auto_update_marketplaces_and_plugins_in_background(
    locations: SettingsLocations, *, update_plugin_op: UpdatePluginOp | None = None
) -> asyncio.Task[None]:
    return asyncio.ensure_future(_auto_update(locations, update_plugin_op))


def _reset_for_tests() -> None:
    global _plugin_update_callback, _pending_notification
    _plugin_update_callback = None
    _pending_notification = None


__all__ = [
    "DISABLE_AUTOUPDATER_ENV",
    "DISABLE_NONESSENTIAL_TRAFFIC_ENV",
    "FORCE_AUTOUPDATE_PLUGINS_ENV",
    "PluginAutoUpdateCallback",
    "PluginOperationResult",
    "UpdatePluginOp",
    "auto_update_marketplaces_and_plugins_in_background",
    "get_auto_updated_plugin_names",
    "get_essential_traffic_only_reason",
    "on_plugins_auto_updated",
    "should_skip_plugin_autoupdate",
    "update_plugins_for_marketplaces",
]
