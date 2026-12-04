from __future__ import annotations

import os
from collections.abc import Mapping

from app.components.design_system.dialog import is_option_number
from app.types.hooks import PromptOption, PromptRequest

HOOK_PROMPTS_ENV = "TDDAGENTS_HOOK_PROMPTS"
PROMPT_CANCELLED = "Prompt cancelled by user"


class PromptCancelled(Exception):
    ...


def hook_prompts_enabled(env: Mapping[str, str] | None = None) -> bool:
    value = (os.environ if env is None else env).get(HOOK_PROMPTS_ENV, "")
    return value.strip().lower() in ("1", "true", "yes", "on")


def render_prompt_dialog(title: str, tool_input_summary: str | None, request: PromptRequest) -> str:
    head = f"⚠ {title}" + (f"  {tool_input_summary}" if tool_input_summary else "")
    lines = [head, request.message]
    for number, option in enumerate(request.options, start=1):
        lines.append(f"  {number}. {option.label}" + (f" — {option.description}" if option.description else ""))
    lines.append(f"Choose 1-{len(request.options)}.")
    return "\n".join(lines)


def parse_prompt_choice(options: tuple[PromptOption, ...], line: str) -> str | None:
    text = line.strip()
    if not is_option_number(text):
        return None
    index = int(text) - 1
    return options[index].key if 0 <= index < len(options) else None


__all__ = [
    "HOOK_PROMPTS_ENV",
    "PROMPT_CANCELLED",
    "PromptCancelled",
    "hook_prompts_enabled",
    "parse_prompt_choice",
    "render_prompt_dialog",
]
