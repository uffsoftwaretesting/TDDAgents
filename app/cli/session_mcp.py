from __future__ import annotations

import asyncio
import dataclasses
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.services.mcp.config import set_mcp_server_enabled
from app.services.mcp.mcp_connection_manager import ReconnectResult, reconnect_mcp_server_impl
from app.services.mcp.sdk_control_transport import SdkControlClientTransport, SendMcpMessage, setup_sdk_mcp_clients
from app.services.mcp.types import ConnectedMCPServer, DisabledMCPServer, FailedMCPServer, McpServerConfig

logger = logging.getLogger(__name__)

BLOCKED_BY_POLICY = "Blocked by enterprise policy (allowedMcpServers/deniedMcpServers)"


def mcp_prefix(server_name: str) -> str:
    from app.services.mcp.normalization import normalize_name_for_mcp

    return f"mcp__{normalize_name_for_mcp(server_name)}__"


def to_scoped_config(raw: Mapping[str, Any]) -> McpServerConfig:
    from app.services.mcp.types import server_config_from_raw

    if raw.get("type") == "sdk":
        return McpServerConfig(type="sdk", scope="dynamic")
    return server_config_from_raw(dict(raw), "dynamic")


def _is_stale(current: McpServerConfig, fresh: McpServerConfig | None) -> bool:
    if fresh is None:
        return current.scope == "dynamic"
    return dataclasses.replace(current, scope="") != dataclasses.replace(fresh, scope="")


@dataclass
class SessionMcp:
    manager: Any
    cwd: str
    on_change: Callable[[], None] = lambda: None
    send_mcp_message: SendMcpMessage | None = None
    settings_locations: Callable[[], Any] | None = None
    is_non_interactive_session: bool = True
    connect_options: dict[str, Any] = field(default_factory=dict)
    hook_dispatcher: Any = None
    ask_host: Any = None
    emit_elicitation_complete: Callable[[str, str], None] | None = None
    sdk_configs: dict[str, McpServerConfig] = field(default_factory=dict)
    sdk_clients: list[Any] = field(default_factory=list)
    sdk_tools: list[Any] = field(default_factory=list)
    sdk_transports: dict[str, SdkControlClientTransport] = field(default_factory=dict)
    dynamic_configs: dict[str, McpServerConfig] = field(default_factory=dict)
    dynamic_clients: list[Any] = field(default_factory=list)
    dynamic_tools: list[Any] = field(default_factory=list)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def all_clients(self) -> list[Any]:
        return [*self.manager.clients, *self.sdk_clients, *self.dynamic_clients]

    def all_tools(self) -> list[Any]:
        seen: set[str] = set()
        tools = []
        for tool in [*self.manager.tools, *self.sdk_tools, *self.dynamic_tools]:
            if tool.name not in seen:
                seen.add(tool.name)
                tools.append(tool)
        return tools

    def find_config(self, name: str) -> McpServerConfig | None:
        from app.services.mcp.config import get_mcp_config_by_name

        if self.settings_locations is not None:
            config = get_mcp_config_by_name(name, self.cwd, self.settings_locations())
            if config is not None:
                return config
        client = next((c for c in self.all_clients() if c.name == name), None)
        return client.config if client is not None else None

    def statuses(self) -> list[dict[str, Any]]:
        from app.cli.print import build_mcp_server_statuses

        configured = [*self.manager.clients, *self.sdk_clients]
        names = {client.name for client in configured}
        clients = [*configured, *(c for c in self.dynamic_clients if c.name not in names)]
        return build_mcp_server_statuses(clients, self.all_tools())

    def elicitation_options(self) -> dict[str, Any]:
        return {"elicitation_callback": self.elicit, "on_elicitation_complete": self.elicitation_complete}

    async def elicit(self, server_name: str, params: Any) -> Any:
        from app.services.mcp.elicitation_handler import build_elicitation_callback

        return await build_elicitation_callback(self.hook_dispatcher, self._ask_host)(server_name, params)

    async def _ask_host(self, *args: Any) -> Any:
        if self.ask_host is None:
            return {"action": "cancel"}
        return await self.ask_host(*args)

    async def elicitation_complete(self, server_name: str, elicitation_id: str) -> None:
        from app.services.mcp.elicitation_handler import build_elicitation_complete_handler

        await build_elicitation_complete_handler(self.hook_dispatcher, self.emit_elicitation_complete)(
            server_name, elicitation_id)

    def find_client(self, name: str) -> Any:
        return next((c for c in self.all_clients() if c.name == name), None)

    async def _close(self, name: str) -> None:
        client = self.find_client(name)
        if isinstance(client, ConnectedMCPServer) and client.cleanup is not None:
            try:
                await client.cleanup()
            except Exception as error:
                logger.debug("MCP server %s: cleanup failed: %s", name, error)

    async def reconnect(self, name: str, config: McpServerConfig) -> ReconnectResult:
        if config.type == "sdk":
            await self.update_sdk(force=True)
            client = next((c for c in self.sdk_clients if c.name == name), None)
            tools = [t for t in self.sdk_tools if t.name.startswith(mcp_prefix(name))]
            return ReconnectResult(client=client or DisabledMCPServer(name=name, config=config), tools=tools)
        await self._close(name)
        result: ReconnectResult = await reconnect_mcp_server_impl(name, config, cwd=self.cwd, **self.connect_options)
        self.apply_reconnect(name, result)
        return result

    async def clear_server(self, name: str, config: McpServerConfig) -> None:
        await self._close(name)
        prefix = mcp_prefix(name)
        failed = FailedMCPServer(name=name, config=config)
        self.manager.clients = [failed if c.name == name else c for c in self.manager.clients]
        self.manager.tools = [t for t in self.manager.tools if not t.name.startswith(prefix)]
        self.dynamic_clients = [failed if c.name == name else c for c in self.dynamic_clients]
        self.dynamic_tools = [t for t in self.dynamic_tools if not t.name.startswith(prefix)]
        self.on_change()

    def apply_reconnect(self, name: str, result: ReconnectResult) -> None:
        prefix = mcp_prefix(name)
        if name in self.dynamic_configs:
            self.dynamic_clients = [*(c for c in self.dynamic_clients if c.name != name), result.client]
            self.dynamic_tools = [*(t for t in self.dynamic_tools if not t.name.startswith(prefix)), *result.tools]
        else:
            self.manager.clients = [result.client if c.name == name else c for c in self.manager.clients]
            if not any(c.name == name for c in self.manager.clients):
                self.manager.clients.append(result.client)
            self.manager.tools = [*(t for t in self.manager.tools if not t.name.startswith(prefix)), *result.tools]
        self.on_change()

    async def disable(self, name: str, config: McpServerConfig) -> None:
        set_mcp_server_enabled(name, False, self.cwd)
        await self._close(name)
        prefix = mcp_prefix(name)
        disabled = DisabledMCPServer(name=name, config=config)
        self.manager.clients = [disabled if c.name == name else c for c in self.manager.clients]
        self.manager.tools = [t for t in self.manager.tools if not t.name.startswith(prefix)]
        self.dynamic_clients = [disabled if c.name == name else c for c in self.dynamic_clients]
        self.dynamic_tools = [t for t in self.dynamic_tools if not t.name.startswith(prefix)]
        self.on_change()

    async def enable(self, name: str, config: McpServerConfig) -> ReconnectResult:
        set_mcp_server_enabled(name, True, self.cwd)
        return await self.reconnect(name, config)

    def add_sdk_servers(self, names: Sequence[str]) -> None:
        for name in names:
            self.sdk_configs[name] = McpServerConfig(type="sdk", scope="dynamic")

    async def update_sdk(self, force: bool = False) -> None:
        if self.send_mcp_message is None:
            return
        current, connected = set(self.sdk_configs), {c.name for c in self.sdk_clients}
        changed = force or current != connected or any(
            getattr(c, "type", None) in ("pending", "failed") for c in self.sdk_clients)
        if not changed:
            return
        for client in self.sdk_clients:
            if isinstance(client, ConnectedMCPServer) and client.cleanup is not None:
                await client.cleanup()
        self.sdk_clients, self.sdk_tools, self.sdk_transports = await setup_sdk_mcp_clients(
            self.sdk_configs, self.send_mcp_message, cwd=self.cwd)
        self.on_change()

    async def deliver(self, server_name: str, message: Mapping[str, Any]) -> None:
        transport = self.sdk_transports.get(server_name)
        if transport is not None:
            await transport.deliver(message)

    async def set_servers(self, servers: Mapping[str, Mapping[str, Any]]) -> tuple[dict[str, Any], bool]:
        async with self._lock:
            return await self._set_servers(servers)

    async def _set_servers(self, servers: Mapping[str, Mapping[str, Any]]) -> tuple[dict[str, Any], bool]:
        from app.services.mcp.config import filter_mcp_servers_by_policy

        scoped = {name: to_scoped_config(raw) for name, raw in servers.items()}
        if self.settings_locations is not None:
            allowed, blocked = filter_mcp_servers_by_policy(scoped, self.settings_locations())
        else:
            allowed, blocked = scoped, []
        errors: dict[str, str] = {name: BLOCKED_BY_POLICY for name in blocked}
        sdk = {n: c for n, c in allowed.items() if c.type == "sdk"}
        process = {n: c for n, c in allowed.items() if c.type != "sdk"}
        sdk_added, sdk_removed = [], []
        for name in list(self.sdk_configs):
            if name not in sdk:
                client = next((c for c in self.sdk_clients if c.name == name), None)
                if isinstance(client, ConnectedMCPServer) and client.cleanup is not None:
                    await client.cleanup()
                self.sdk_clients = [c for c in self.sdk_clients if c.name != name]
                self.sdk_tools = [t for t in self.sdk_tools if not t.name.startswith(mcp_prefix(name))]
                self.sdk_configs.pop(name)
                sdk_removed.append(name)
        for name, config in sdk.items():
            if name not in self.sdk_configs:
                self.sdk_configs[name] = config
                sdk_added.append(name)
        added, removed, process_errors = await self._reconcile(process)
        self.on_change()
        response = {"added": [*sdk_added, *added], "removed": [*sdk_removed, *removed],
                    "errors": {**errors, **process_errors}}
        return response, bool(sdk_added or sdk_removed)

    async def _reconcile(self, desired: Mapping[str, McpServerConfig]) -> tuple[list[str], list[str], dict[str, str]]:
        from app.services.mcp.client import connect_to_server, fetch_tools_for_client
        from app.tools.mcp_tool.mcp_tool import build_mcp_tool

        current = dict(self.dynamic_configs)
        to_remove = [n for n in current if n not in desired]
        to_add = [n for n in desired if n not in current]
        to_replace = [n for n in current if n in desired and current[n] != desired[n]]
        removed: list[str] = []
        added: list[str] = []
        errors: dict[str, str] = {}
        for name in [*to_remove, *to_replace]:
            client = next((c for c in self.dynamic_clients if c.name == name), None)
            if isinstance(client, ConnectedMCPServer) and client.cleanup is not None:
                try:
                    await client.cleanup()
                except Exception as error:
                    logger.error("MCP server %s: cleanup failed: %s", name, error)
            self.dynamic_tools = [t for t in self.dynamic_tools if not t.name.startswith(mcp_prefix(name))]
            self.dynamic_clients = [c for c in self.dynamic_clients if c.name != name]
            if name in to_remove:
                removed.append(name)
        for name in [*to_add, *to_replace]:
            config = desired[name]
            try:
                client = await connect_to_server(name, config, cwd=self.cwd, **self.connect_options)
                self.dynamic_clients.append(client)
                if isinstance(client, ConnectedMCPServer):
                    self.dynamic_tools.extend(build_mcp_tool(client, d) for d in await fetch_tools_for_client(client))
                elif getattr(client, "type", None) == "failed":
                    errors[name] = getattr(client, "error", None) or "Connection failed"
                added.append(name)
            except Exception as error:
                errors[name] = str(error)
        self.dynamic_configs = {name: dataclasses.replace(config) for name, config in desired.items()}
        return added, removed, errors

    async def refresh_plugin_servers(self) -> dict[str, list[str]]:
        from app.services.mcp.config import get_claude_code_mcp_configs

        if self.settings_locations is None:
            return {"added": [], "removed": []}
        async with self._lock:
            configs, _ = await get_claude_code_mcp_configs(
                self.cwd, self.settings_locations(), is_non_interactive_session=self.is_non_interactive_session)
            stale = [c for c in self.manager.clients if _is_stale(c.config, configs.get(c.name))]
            for client in stale:
                if isinstance(client, ConnectedMCPServer) and client.cleanup is not None:
                    try:
                        await client.cleanup()
                    except Exception as error:
                        logger.error("MCP server %s: cleanup failed: %s", client.name, error)
            stale_names = {c.name for c in stale}
            self.manager.clients = [c for c in self.manager.clients if c.name not in stale_names]
            self.manager.tools = [t for t in self.manager.tools
                                  if not any(t.name.startswith(mcp_prefix(n)) for n in stale_names)]
            held = {c.name for c in self.manager.clients} | set(self.sdk_configs) | set(self.dynamic_configs)
            new = {name: config for name, config in configs.items() if name not in held}
            if new:
                await self.manager.connect(new)
        removed = sorted(stale_names - set(new))
        logger.debug("Plugin MCP refresh: added=%d, removed=%d", len(new), len(removed))
        self.on_change()
        return {"added": list(new), "removed": removed}

    async def aclose(self) -> None:
        for client in [*self.sdk_clients, *self.dynamic_clients]:
            if isinstance(client, ConnectedMCPServer) and client.cleanup is not None:
                try:
                    await client.cleanup()
                except Exception as error:
                    logger.warning("MCP server %s: cleanup failed: %s", client.name, error)


__all__ = ["BLOCKED_BY_POLICY", "SessionMcp", "mcp_prefix", "to_scoped_config"]
