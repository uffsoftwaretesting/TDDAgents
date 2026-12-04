from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.messages import ToolMessage

from app.components.fallback_tool_use_error_message import fallback_tool_use_error_text
from app.services.tools.tool_execution import CANCEL_MESSAGE
from app.tool import Tool, find_tool_by_name
from app.utils.messages import (
    INTERRUPT_MESSAGE_FOR_TOOL_USE,
    REJECT_MESSAGE,
    REJECT_MESSAGE_WITH_REASON_PREFIX,
)

INTERRUPTED_BY_USER = "Interrupted · What should TDDAgents do instead?"
TOOL_USE_REJECTED = "Tool use rejected"
RESULT_PREVIEW_CHARS = 200


def _content_text(message: ToolMessage) -> str | None:
    return message.content if isinstance(message.content, str) else None


def _first_line(message: ToolMessage) -> str:
    content = message.content if isinstance(message.content, str) else " ".join(
        str(block.get("text", "")) for block in message.content
        if isinstance(block, dict) and block.get("type") == "text")
    content = content.strip()
    return content.splitlines()[0][:RESULT_PREVIEW_CHARS] if content else "(no output)"


def _is_error(message: ToolMessage) -> bool:
    return message.status == "error" or bool(message.additional_kwargs.get("is_error"))


def tool_result_text(message: ToolMessage, call: Mapping[str, Any] | None, tools: Sequence[Tool],
                     *, verbose: bool = False, context: Any = None) -> str | None:
    content = _content_text(message)
    if content is not None and content.startswith(CANCEL_MESSAGE):
        return INTERRUPTED_BY_USER
    if content is not None and (content.startswith(REJECT_MESSAGE) or content == INTERRUPT_MESSAGE_FOR_TOOL_USE):
        return INTERRUPTED_BY_USER
    if _is_error(message):
        if content is not None and INTERRUPT_MESSAGE_FOR_TOOL_USE in content:
            return "Interrupted"
        if content is not None and content.startswith(REJECT_MESSAGE_WITH_REASON_PREFIX):
            return TOOL_USE_REJECTED
        return fallback_tool_use_error_text(message.content, verbose)
    tool = find_tool_by_name(tools, str(call.get("name"))) if call is not None else None
    output = message.additional_kwargs.get("tool_use_result")
    if tool is not None and output is not None:
        rendered = tool.render_tool_result_message(output, verbose, context)
        if rendered is not None:
            return rendered or None
    return _first_line(message)


__all__ = [
    "INTERRUPTED_BY_USER",
    "RESULT_PREVIEW_CHARS",
    "TOOL_USE_REJECTED",
    "tool_result_text",
]
