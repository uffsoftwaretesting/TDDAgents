from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.constants.tool_limits import TOOL_SUMMARY_MAX_LENGTH
from app.utils.truncate import truncate


def _operation(operation: Mapping[str, Any]) -> str:
    parts = [str(operation.get("op"))]
    if operation.get("id"):
        parts.append(str(operation["id"]))
    if operation.get("text"):
        parts.append(f'"{truncate(str(operation["text"]), TOOL_SUMMARY_MAX_LENGTH, single_line=True)}"')
    return " ".join(parts)


def render_tool_use_message(input: dict[str, Any], verbose: bool) -> str | None:
    operations = [op for op in input.get("operations") or [] if isinstance(op, Mapping)]
    if not operations:
        return None
    return ", ".join(_operation(operation) for operation in operations)


__all__ = ["render_tool_use_message"]
