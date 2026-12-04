from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage
from rich.box import ROUNDED
from rich.panel import Panel

from app.components.design_system import theme
from app.components.design_system.question_box import PlanMarkdown
from app.components.design_system.rich_render import to_ansi

FINAL_MESSAGE_TITLE = " ⚠ TDDAgents "
TURN_ENDING_STOP_REASONS = frozenset({"end_turn", "stop_sequence", "stop"})


def stop_reason_of(message: Any) -> str | None:
    metadata = getattr(message, "response_metadata", None)
    if not isinstance(metadata, dict):
        return None
    reason = metadata.get("stop_reason") or metadata.get("finish_reason")
    return reason if isinstance(reason, str) else None


def is_turn_final_text(message: Any, text: str) -> bool:
    return (isinstance(message, AIMessage) and bool(text.strip()) and not message.tool_calls
            and stop_reason_of(message) in TURN_ENDING_STOP_REASONS)


def style_final_message(text: str, width: int) -> str:
    panel = Panel(PlanMarkdown(text.strip()), box=ROUNDED, title=FINAL_MESSAGE_TITLE, title_align="left",
                  border_style=f"bold {theme.FINAL_MESSAGE}", padding=(0, 1), width=width)
    return to_ansi(panel, width)


__all__ = ["FINAL_MESSAGE_TITLE", "TURN_ENDING_STOP_REASONS", "is_turn_final_text", "stop_reason_of",
           "style_final_message"]
