from __future__ import annotations

import asyncio
import json
import logging
import weakref
from collections.abc import Callable, Mapping
from typing import Any, cast

from app.schemas.hooks import HookMatcher, parse_hooks_settings
from app.types.permissions import PermissionRuleSource
from app.types.plugin import LoadedPlugin
from app.utils.hooks.hook_events import HOOK_EVENTS
from app.utils.plugins.plugin_loader import load_all_plugins_cache_only
from app.utils.settings.settings import (
    SettingsLocations,
    get_settings_for_source,
    load_settings,
)

logger = logging.getLogger("TDDOrchestrator.Plugins")

_generation = 0
_dispatchers: weakref.WeakValueDictionary[int, Any] = weakref.WeakValueDictionary()
_background: set[asyncio.Task[None]] = set()


def convert_plugin_hooks_to_matchers(plugin: LoadedPlugin) -> dict[str, list[HookMatcher]]:
    matchers: dict[str, list[HookMatcher]] = {event: [] for event in HOOK_EVENTS}
    if not plugin.hooks_config:
        return matchers
    parsed = parse_hooks_settings(plugin.hooks_config, origin=f"plugin {plugin.name}")
    for event, event_matchers in parsed.items():
        if event not in matchers:
            continue
        for matcher in event_matchers:
            if matcher.hooks:
                matchers[event].append(HookMatcher(
                    hooks=matcher.hooks, matcher=matcher.matcher, plugin_root=plugin.path,
                    plugin_name=plugin.name, plugin_id=plugin.source))
    return matchers


def _locations_of(dispatcher: Any) -> SettingsLocations:
    locations = getattr(dispatcher, "settings_locations", None)
    if locations is None:
        raise ValueError("The hook dispatcher has no settings locations to load plugins from")
    return cast(SettingsLocations, locations)


async def load_plugin_hooks(dispatcher: Any) -> None:
    if dispatcher.plugin_hooks_generation == _generation:
        return
    generation = _generation
    result = await load_all_plugins_cache_only(_locations_of(dispatcher))
    all_hooks: dict[str, list[HookMatcher]] = {event: [] for event in HOOK_EVENTS}
    for plugin in result.enabled:
        if not plugin.hooks_config:
            continue
        logger.debug("Loading hooks from plugin: %s", plugin.name)
        for event, matchers in convert_plugin_hooks_to_matchers(plugin).items():
            all_hooks[event].extend(matchers)
    dispatcher.clear_registered_plugin_hooks()
    dispatcher.register_hook_callbacks({event: matchers for event, matchers in all_hooks.items() if matchers})
    dispatcher.plugin_hooks_generation = generation
    _dispatchers[id(dispatcher)] = dispatcher
    total = sum(len(m.hooks) for matchers in all_hooks.values() for m in matchers)
    logger.debug("Registered %d hooks from %d plugins", total, len(result.enabled))


def clear_plugin_hook_cache() -> None:
    global _generation
    _generation += 1


async def prune_removed_plugin_hooks() -> None:
    for dispatcher in list(_dispatchers.values()):
        if not any(m.plugin_root is not None for ms in dispatcher.registered_matchers.values() for m in ms):
            continue
        result = await load_all_plugins_cache_only(_locations_of(dispatcher))
        enabled_roots = {p.path for p in result.enabled}
        survivors = {
            event: [m for m in matchers if m.plugin_root is not None and m.plugin_root in enabled_roots]
            for event, matchers in dispatcher.registered_matchers.items()
        }
        dispatcher.clear_registered_plugin_hooks()
        dispatcher.register_hook_callbacks({event: kept for event, kept in survivors.items() if kept})


def prune_removed_plugin_hooks_in_background() -> None:
    if not _dispatchers:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.debug("pruneRemovedPluginHooks: no running event loop, skipped")
        return

    async def run() -> None:
        try:
            await prune_removed_plugin_hooks()
        except Exception as exc:
            logger.error("pruneRemovedPluginHooks failed: %s", exc)

    task = loop.create_task(run())
    _background.add(task)
    task.add_done_callback(_background.discard)


def get_plugin_affecting_settings_snapshot(locations: SettingsLocations) -> str:
    merged = load_settings(locations)
    policy = get_settings_for_source(PermissionRuleSource.POLICY_SETTINGS, locations) or {}

    def sort_keys(value: Any) -> dict[str, Any]:
        return dict(sorted(value.items())) if isinstance(value, Mapping) else {}

    return json.dumps({
        "enabledPlugins": sort_keys(merged.get("enabledPlugins")),
        "extraKnownMarketplaces": sort_keys(merged.get("extraKnownMarketplaces")),
        "strictKnownMarketplaces": policy.get("strictKnownMarketplaces") or [],
        "blockedMarketplaces": policy.get("blockedMarketplaces") or [],
    }, separators=(",", ":"))


def setup_plugin_hook_hot_reload(dispatcher: Any, detector: Any) -> Callable[[], None]:
    from app.utils.debug import log_for_debugging

    locations = _locations_of(dispatcher)
    last = [get_plugin_affecting_settings_snapshot(locations)]

    def on_change(source: Any) -> None:
        if source != PermissionRuleSource.POLICY_SETTINGS:
            return
        snapshot = get_plugin_affecting_settings_snapshot(locations)
        if snapshot == last[0]:
            log_for_debugging("Plugin hooks: skipping reload, plugin-affecting settings unchanged")
            return
        last[0] = snapshot
        log_for_debugging("Plugin hooks: reloading due to plugin-affecting settings change")
        from app.utils.plugins.plugin_loader import clear_plugin_cache

        clear_plugin_cache("loadPluginHooks: plugin-affecting settings changed")
        clear_plugin_hook_cache()

        async def reload() -> None:
            try:
                await load_plugin_hooks(dispatcher)
            except Exception as exc:
                logger.error("Plugin hooks reload failed: %s", exc)

        task = asyncio.ensure_future(reload())
        _background.add(task)
        task.add_done_callback(_background.discard)

    unsubscribe: Callable[[], None] = detector.subscribe(on_change)
    return unsubscribe


__all__ = [
    "clear_plugin_hook_cache",
    "convert_plugin_hooks_to_matchers",
    "get_plugin_affecting_settings_snapshot",
    "load_plugin_hooks",
    "prune_removed_plugin_hooks",
    "prune_removed_plugin_hooks_in_background",
    "setup_plugin_hook_hot_reload",
]
