from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.tool import Tool, find_tool_by_name

TOOL_USE_DOT = "⏺"


def render_tool_use_row(call: Mapping[str, Any], tools: Sequence[Tool], context: Any = None,
                        *, verbose: bool = False) -> str | None:
    name = str(call.get("name"))
    args = dict(call.get("args") or {})
    tool = find_tool_by_name(tools, name)
    if tool is None:
        return f"{TOOL_USE_DOT} {name}"
    user_facing_name = tool.user_facing_name(args)
    if user_facing_name == "":
        return None
    rendered = tool.render_tool_use_message(args, verbose, context)
    if rendered is None:
        return None
    return f"{TOOL_USE_DOT} {user_facing_name}({rendered})" if rendered else f"{TOOL_USE_DOT} {user_facing_name}"


__all__ = ["TOOL_USE_DOT", "render_tool_use_row"]
