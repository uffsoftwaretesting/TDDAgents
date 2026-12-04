from __future__ import annotations

from typing import Any


def render_tool_use_message(input: dict[str, Any], verbose: bool) -> str | None:
    skill = input.get("skill")
    return str(skill) if skill else None


__all__ = ["render_tool_use_message"]
