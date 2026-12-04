from __future__ import annotations

from typing import Any

from app.components.file_edit_tool_updated_message import file_edit_tool_updated_message
from app.utils.file import get_absolute_and_relative_paths, get_display_path

MAX_LINES_TO_RENDER = 10
EOL = "\n"


def user_facing_name(input: dict[str, Any] | None) -> str:
    return "Write"


def render_tool_use_message(input: dict[str, Any], verbose: bool, context: Any = None) -> str | None:
    file_path = input.get("file_path")
    if not file_path:
        return None
    return str(file_path) if verbose else get_display_path(str(file_path), context)


def get_tool_use_summary(input: dict[str, Any] | None, context: Any = None) -> str | None:
    if not input or not input.get("file_path"):
        return None
    return get_display_path(str(input["file_path"]), context)


def get_activity_description(input: dict[str, Any] | None, context: Any = None) -> str | None:
    summary = get_tool_use_summary(input, context)
    return f"Writing {summary}" if summary else "Writing file"


def count_lines(content: str) -> int:
    parts = content.split(EOL)
    return len(parts) - 1 if content.endswith(EOL) else len(parts)


def file_write_tool_created_message(file_path: str, content: str, verbose: bool, context: Any = None) -> str:
    content_with_fallback = content or "(No content)"
    num_lines = count_lines(content)
    if not verbose:
        return f"Wrote {num_lines} lines to {get_absolute_and_relative_paths(file_path, context)[1] or ''}"
    plus_lines = num_lines - MAX_LINES_TO_RENDER
    shown_path = file_path if verbose else (get_absolute_and_relative_paths(file_path, context)[1] or "")
    code = content_with_fallback if verbose else "\n".join(content_with_fallback.split("\n")[:MAX_LINES_TO_RENDER])
    parts = [f"Wrote {num_lines} lines to {shown_path}", code]
    if not verbose and plus_lines > 0:
        parts.append(f"… +{plus_lines} {'line' if plus_lines == 1 else 'lines'}")
    return "\n".join(parts)


def render_tool_result_message(output: Any, verbose: bool, context: Any = None) -> str | None:
    if not isinstance(output, dict):
        return None
    if output.get("type") == "create":
        return file_write_tool_created_message(str(output.get("filePath") or ""), str(output.get("content") or ""),
                                               verbose, context)
    if output.get("type") == "update":
        return file_edit_tool_updated_message(output.get("structuredPatch") or [], verbose)
    return None
