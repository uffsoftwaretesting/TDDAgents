from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).with_name("prompt.md")
E_TOOL_USE_SUMMARY_GENERATION_FAILED = 344

QueryHaiku = Callable[[str, str], Awaitable[str]]


@dataclass(frozen=True, slots=True)
class ToolInfo:
    name: str
    input: Any
    output: Any


def tool_use_summary_system_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").strip()


def truncate_json(value: Any, max_length: int) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return "[unable to serialize]"
    if len(text) <= max_length:
        return text
    return text[: max_length - 3] + "..."


async def generate_tool_use_summary(
    tools: Sequence[ToolInfo], query: QueryHaiku, *, last_assistant_text: str | None = None
) -> str | None:
    if not tools:
        return None
    try:
        summaries = "\n\n".join(
            f"Tool: {tool.name}\nInput: {truncate_json(tool.input, 300)}\nOutput: {truncate_json(tool.output, 300)}"
            for tool in tools
        )
        prefix = (f"User's intent (from assistant's last message): {last_assistant_text[:200]}\n\n"
                  if last_assistant_text else "")
        reply = await query(tool_use_summary_system_prompt(), f"{prefix}Tools completed:\n\n{summaries}\n\nLabel:")
        return reply.strip() or None
    except Exception as exc:
        logger.error("Tool use summary generation failed (errorId %s): %s", E_TOOL_USE_SUMMARY_GENERATION_FAILED,
                     exc)
        return None


__all__ = [
    "E_TOOL_USE_SUMMARY_GENERATION_FAILED",
    "QueryHaiku",
    "ToolInfo",
    "generate_tool_use_summary",
    "tool_use_summary_system_prompt",
    "truncate_json",
]
