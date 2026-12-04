from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from app.state.app_state_store import AppState
from app.tools.agent_tool.load_agents_dir import AgentDefinition, get_agent_definitions_with_overrides
from app.types.plugin import LoadedPlugin, PluginError
from app.utils.plugins.cache_utils import clear_all_caches
from app.utils.plugins.orphaned_plugin_filter import clear_plugin_cache_exclusions
from app.utils.plugins.plugin_loader import load_all_plugins
from app.utils.settings.settings import SettingsLocations

logger = logging.getLogger("TDDOrchestrator.Plugins")

SetAppState = Callable[[Callable[[AppState], AppState]], None]


@dataclass(frozen=True)
class RefreshActivePluginsResult:
    enabled_count: int
    disabled_count: int
    command_count: int
    agent_count: int
    hook_count: int
    mcp_count: int
    lsp_count: int
    error_count: int
    agent_definitions: dict[str, AgentDefinition] = field(default_factory=dict)
    plugin_commands: list[Any] = field(default_factory=list)


async def _get_plugin_commands(locations: SettingsLocations) -> list[Any]:
    from app.utils.plugins.load_plugin_commands import get_plugin_commands

    return list(await get_plugin_commands(locations))


async def _load_plugin_mcp_servers(
    plugin: LoadedPlugin, errors: list[PluginError], locations: SettingsLocations
) -> dict[str, dict[str, Any]] | None:
    from app.utils.plugins.mcp_plugin_integration import load_plugin_mcp_servers

    return await load_plugin_mcp_servers(plugin, errors, locations)


async def _load_plugin_lsp_servers(plugin: LoadedPlugin, errors: list[PluginError]) -> dict[str, Any] | None:
    return None


async def _load_plugin_hooks(hook_dispatcher: Any) -> None:
    if hook_dispatcher is None:
        return
    from app.utils.plugins.load_plugin_hooks import load_plugin_hooks

    await load_plugin_hooks(hook_dispatcher)


def _reinitialize_lsp_server_manager() -> None:
    ...


async def _get_agent_definitions(locations: SettingsLocations) -> dict[str, AgentDefinition]:
    from app.utils.plugins.load_plugin_agents import load_plugin_agents

    return get_agent_definitions_with_overrides(project_dir=locations.project_root, user_home=locations.home,
                                                plugin_agents=await load_plugin_agents(locations))


async def refresh_active_plugins(
    set_app_state: SetAppState, locations: SettingsLocations, *, hook_dispatcher: Any = None
) -> RefreshActivePluginsResult:
    logger.debug("refreshActivePlugins: clearing all plugin caches")
    clear_all_caches()
    clear_plugin_cache_exclusions()

    plugin_result = await load_all_plugins(locations)
    plugin_commands, agent_definitions = await asyncio.gather(
        _get_plugin_commands(locations), _get_agent_definitions(locations))
    enabled, disabled, errors = plugin_result.enabled, plugin_result.disabled, plugin_result.errors

    async def mcp_one(plugin: LoadedPlugin) -> int:
        if plugin.mcp_servers:
            return len(plugin.mcp_servers)
        servers = await _load_plugin_mcp_servers(plugin, errors, locations)
        if servers:
            plugin.mcp_servers = servers
        return len(servers) if servers else 0

    async def lsp_one(plugin: LoadedPlugin) -> int:
        if plugin.lsp_servers:
            return len(plugin.lsp_servers)
        servers = await _load_plugin_lsp_servers(plugin, errors)
        if servers:
            plugin.lsp_servers = servers
        return len(servers) if servers else 0

    mcp_counts, lsp_counts = await asyncio.gather(
        asyncio.gather(*(mcp_one(p) for p in enabled)),
        asyncio.gather(*(lsp_one(p) for p in enabled)),
    )
    mcp_count, lsp_count = sum(mcp_counts), sum(lsp_counts)

    def swap(prev: AppState) -> AppState:
        plugins = replace(
            prev.plugins,
            enabled=tuple(enabled),
            disabled=tuple(disabled),
            commands=tuple(plugin_commands),
            errors=tuple(merge_plugin_errors(prev.plugins.errors, errors)),
            needs_refresh=False,
        )
        return replace(prev, plugins=plugins, mcp_plugin_reconnect_key=prev.mcp_plugin_reconnect_key + 1)

    set_app_state(swap)
    _reinitialize_lsp_server_manager()

    hook_load_failed = False
    try:
        await _load_plugin_hooks(hook_dispatcher)
    except Exception as exc:
        hook_load_failed = True
        logger.error("refreshActivePlugins: loadPluginHooks failed: %s", exc)

    hook_count = sum(_count_hooks(p.hooks_config) for p in enabled)
    logger.debug(
        "refreshActivePlugins: %d enabled, %d commands, %d agents, %d hooks, %d MCP, %d LSP",
        len(enabled), len(plugin_commands), len(agent_definitions), hook_count, mcp_count, lsp_count,
    )
    return RefreshActivePluginsResult(
        enabled_count=len(enabled),
        disabled_count=len(disabled),
        command_count=len(plugin_commands),
        agent_count=len(agent_definitions),
        hook_count=hook_count,
        mcp_count=mcp_count,
        lsp_count=lsp_count,
        error_count=len(errors) + (1 if hook_load_failed else 0),
        agent_definitions=agent_definitions,
        plugin_commands=plugin_commands,
    )


def _count_hooks(hooks_config: Mapping[str, Any] | None) -> int:
    if not hooks_config:
        return 0
    return sum(len(m.get("hooks") or []) for matchers in hooks_config.values() for m in (matchers or []))


def _error_key(error: Mapping[str, Any]) -> str:
    if error["type"] == "generic-error":
        return f"generic-error:{error['source']}:{error['error']}"
    return f"{error['type']}:{error['source']}"


def merge_plugin_errors(
    existing: tuple[PluginError, ...] | list[PluginError], fresh: list[PluginError]
) -> list[PluginError]:
    preserved = [e for e in existing if e["source"] == "lsp-manager" or e["source"].startswith("plugin:")]
    fresh_keys = {_error_key(e) for e in fresh}
    deduped = [e for e in preserved if _error_key(e) not in fresh_keys]
    return [*deduped, *fresh]


__all__ = ["RefreshActivePluginsResult", "SetAppState", "merge_plugin_errors", "refresh_active_plugins"]
