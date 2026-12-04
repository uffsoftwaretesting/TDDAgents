from __future__ import annotations

from typing import Any


def user_facing_name(input: dict[str, Any] | None) -> str:
    return "readMcpResource"


def render_tool_use_message(input: dict[str, Any], verbose: bool) -> str | None:
    uri, server = input.get("uri"), input.get("server")
    if not uri or not server:
        return None
    return f'Read resource "{uri}" from server "{server}"'


__all__ = ["render_tool_use_message", "user_facing_name"]
