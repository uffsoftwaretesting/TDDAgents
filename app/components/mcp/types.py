from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.services.mcp.auth import ClaudeAuthProvider, perform_mcp_oauth_flow, revoke_server_tokens
from app.services.mcp.types import McpServerConfig


@dataclass(frozen=True)
class ServerInfo:
    name: str
    client: Any
    scope: str
    transport: str
    config: McpServerConfig
    is_authenticated: bool | None = None


@dataclass(frozen=True, slots=True)
class Complete:
    message: str


BACK = "back"
VIEW_TOOLS = "tools"

MenuOutcome = Complete | str


async def _stored_tokens(name: str, config: McpServerConfig) -> Any:
    return await ClaudeAuthProvider(name, config).tokens()


@dataclass
class McpPanelContext:
    mcp: Any
    cwd: str
    managed_dir: Path | None = None
    log_file: Path | None = None
    perform_oauth_flow: Callable[..., Awaitable[None]] = perform_mcp_oauth_flow
    revoke_server_tokens: Callable[..., Awaitable[None]] = revoke_server_tokens
    read_tokens: Callable[[str, McpServerConfig], Awaitable[Any]] = _stored_tokens


__all__ = ["BACK", "VIEW_TOOLS", "Complete", "McpPanelContext", "MenuOutcome", "ServerInfo"]
