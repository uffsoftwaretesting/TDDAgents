from __future__ import annotations

from typing import Any


def user_facing_name(input: dict[str, Any] | None) -> str:
    return "listMcpResources"


def render_tool_use_message(input: dict[str, Any], verbose: bool) -> str | None:
    server = input.get("server")
    return f'List MCP resources from server "{server}"' if server else "List all MCP resources"


__all__ = ["render_tool_use_message", "user_facing_name"]
