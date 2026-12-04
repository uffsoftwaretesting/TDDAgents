from __future__ import annotations

import shutil
from collections.abc import Mapping
from typing import Any

TOP_LEFT, TOP_RIGHT, BOTTOM_LEFT, BOTTOM_RIGHT = "┌", "┐", "└", "┘"
HORIZONTAL, VERTICAL, TEE_LEFT, TEE_RIGHT = "─", "│", "├", "┤"

DEFAULT_MAX_LINES = 20
DEFAULT_MIN_WIDTH = 40


def has_any_preview(question: Mapping[str, Any]) -> bool:
    return not question.get("multiSelect") and any(
        isinstance(option, Mapping) and option.get("preview") for option in question.get("options") or ())


def preview_box(content: str, max_lines: int | None = None, min_width: int = DEFAULT_MIN_WIDTH,
                max_width: int | None = None) -> list[str]:
    effective_max_width = max_width if max_width is not None else shutil.get_terminal_size().columns - 4
    effective_max_lines = max_lines if max_lines is not None else DEFAULT_MAX_LINES
    content_lines = content.split("\n")
    is_truncated = len(content_lines) > effective_max_lines
    lines = content_lines[:effective_max_lines] if is_truncated else content_lines
    content_width = max(min_width, *(len(line) for line in lines))
    box_width = min(content_width + 4, effective_max_width)
    inner_width = box_width - 4
    out = [f"{TOP_LEFT}{HORIZONTAL * (box_width - 2)}{TOP_RIGHT}"]
    for line in lines:
        shown = line[:inner_width]
        out.append(f"{VERTICAL} {shown}{' ' * max(0, inner_width - len(shown))} {VERTICAL}")
    if is_truncated:
        hidden = len(content_lines) - effective_max_lines
        label = f"{HORIZONTAL * 3} ✂ {HORIZONTAL * 3} {hidden} lines hidden "
        out.append(f"{TEE_LEFT}{label}{HORIZONTAL * max(0, box_width - 2 - len(label))}{TEE_RIGHT}")
    out.append(f"{BOTTOM_LEFT}{HORIZONTAL * (box_width - 2)}{BOTTOM_RIGHT}")
    return out


__all__ = [
    "BOTTOM_LEFT",
    "BOTTOM_RIGHT",
    "DEFAULT_MAX_LINES",
    "DEFAULT_MIN_WIDTH",
    "HORIZONTAL",
    "TEE_LEFT",
    "TEE_RIGHT",
    "TOP_LEFT",
    "TOP_RIGHT",
    "VERTICAL",
    "has_any_preview",
    "preview_box",
]
