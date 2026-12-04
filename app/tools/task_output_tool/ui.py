from __future__ import annotations

from typing import Any


def user_facing_name(input: dict[str, Any] | None) -> str:
    return "Task Output"


def render_tool_use_message(input: dict[str, Any], verbose: bool) -> str | None:
    if not input.get("block", True):
        return "non-blocking"
    return ""


__all__ = ["render_tool_use_message", "user_facing_name"]
