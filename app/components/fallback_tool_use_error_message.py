from __future__ import annotations

from typing import Any

from app.utils.messages import extract_tag
from app.utils.sandbox.sandbox_ui_utils import remove_sandbox_violation_tags

MAX_RENDERED_LINES = 10


def fallback_tool_use_error_text(result: Any, verbose: bool) -> str:
    if not isinstance(result, str):
        error = "Tool execution failed"
    else:
        extracted = extract_tag(result, "tool_use_error") or result
        trimmed = remove_sandbox_violation_tags(extracted).replace("<error>", "").replace("</error>", "").strip()
        if not verbose and "InputValidationError: " in trimmed:
            error = "Invalid tool parameters"
        elif trimmed.startswith(("Error: ", "Cancelled: ")):
            error = trimmed
        else:
            error = f"Error: {trimmed}"
    if verbose:
        return error
    lines = error.split("\n")
    plus_lines = len(lines) - MAX_RENDERED_LINES
    shown = "\n".join(lines[:MAX_RENDERED_LINES])
    return f"{shown}\n… +{plus_lines} {'line' if plus_lines == 1 else 'lines'}" if plus_lines > 0 else shown


__all__ = ["MAX_RENDERED_LINES", "fallback_tool_use_error_text"]
