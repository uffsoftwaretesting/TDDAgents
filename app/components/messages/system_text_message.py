from __future__ import annotations

from typing import Literal

from rich.text import Text

from app.components.design_system import theme
from app.components.design_system.rich_render import to_ansi
from app.utils.messages import StopHookSummaryMessage

NoticeLevel = Literal["info", "success", "warning", "error", "plan"]
NOTICE_STYLES: dict[str, str] = {"info": theme.INACTIVE, "success": theme.SUCCESS, "warning": theme.WARNING,
                                 "error": theme.ERROR, "plan": theme.PLAN_MODE}
WARNING_MARK = "⚠"

BLACK_CIRCLE = "●"
GUTTER = "  ⎿  "


def _info_text(command: str, prompt_text: str | None) -> str:
    return f"prompt: {prompt_text or ''}" if command == "prompt" else command


def render_stop_hook_summary(message: StopHookSummaryMessage, *, verbose: bool = False) -> list[str]:
    count = message.hook_count
    hooks = "hook" if count == 1 else "hooks"
    if not message.hook_errors and not message.prevented_continuation and not message.hook_label:
        return []
    if message.hook_label:
        return [f"{GUTTER}Ran {count} {message.hook_label} {hooks}"]
    lines = [f"{BLACK_CIRCLE} Ran {count} stop {hooks}"]
    if verbose:
        lines += [f"{GUTTER}{_info_text(info.command, info.prompt_text)}" for info in message.hook_infos]
    if message.prevented_continuation and message.stop_reason:
        lines.append(f"{GUTTER}{message.stop_reason}")
    lines += [f"{GUTTER}Stop hook error: {error}" for error in message.hook_errors]
    return lines


NOTICE_MARKS = (WARNING_MARK, "✔", "⏸")


def notice(text: str, level: NoticeLevel, *, color: bool, width: int = 200) -> str:
    if not color:
        return text
    if level in ("warning", "error") and not text.startswith(WARNING_MARK):
        text = f"{WARNING_MARK} {text}"
    mark = next((m for m in NOTICE_MARKS if text.startswith(m + " ")), None)
    if mark is None or level == "info":
        return to_ansi(Text(text, style=theme.TEXT), width)
    return to_ansi(Text.assemble((mark, NOTICE_STYLES[level]), (text[len(mark):], theme.TEXT)), width)


__all__ = ["BLACK_CIRCLE", "GUTTER", "NOTICE_MARKS", "NOTICE_STYLES", "NoticeLevel", "notice",
           "render_stop_hook_summary"]
