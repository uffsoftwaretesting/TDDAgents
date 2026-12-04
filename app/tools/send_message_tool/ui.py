from __future__ import annotations

from typing import Any


def user_facing_name(input: dict[str, Any] | None) -> str:
    return "SendMessage"


def render_tool_use_message(input: dict[str, Any], verbose: bool) -> str | None:
    return None


__all__ = ["render_tool_use_message", "user_facing_name"]
