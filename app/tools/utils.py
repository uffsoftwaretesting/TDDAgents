from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from app.tool import ToolContext, ToolResult, ValidationResult
from app.utils.file_history import file_history_enabled, file_history_track_edit
from app.utils.file_state_cache import FileState
from app.utils.frontmatter_parser import parse_markdown_frontmatter
from app.utils.permissions.shell_rule_matching import match_wildcard_pattern
from app.utils.session_storage import ensure_message_uuid
from app.utils.tool_result_storage import TOOL_RESULTS_SUBDIR, config_home
from app.workspace.base import WorkspaceNotFound, workspace_path

FILE_NOT_READ_ERROR = "File has not been read yet. Read it first before writing to it."
FILE_MODIFIED_SINCE_READ_ERROR = (
    "File has been modified since read, either by the user or by a linter. "
    "Read it again before attempting to write it."
)


NO_WORKSPACE = ToolResult(content="No workspace available", is_error=True)
VALID = ValidationResult(valid=True)


def get_prompt(path: Path, fallback: str) -> str:
    if path.exists():
        return parse_markdown_frontmatter(path.read_text(encoding="utf-8"))[1]
    return fallback


def invalid(message: str, code: int) -> ValidationResult:
    return ValidationResult(valid=False, message=message, error_code=code)


def host_path(context: ToolContext | None, path: str) -> Path | None:
    if is_persisted_result_path(path):
        return Path(path).expanduser()
    from app.tools.agent_tool.agent_memory import agent_memory_target
    from app.utils.memory_file_detection import auto_memory_target
    from app.utils.plans import session_plan_target

    if context is None:
        return None
    target = (agent_memory_target(context, path) or session_plan_target(context, path)
              or auto_memory_target(context, path))
    return Path(target) if target is not None else None


def outside_host_path(ws: Any, path: str) -> Path | None:
    root = getattr(ws, "root", None)
    if root is None:
        return None
    candidate = Path(str(path).strip()).expanduser()
    if not candidate.is_absolute():
        return None
    candidate = Path(os.path.normpath(candidate))
    base = Path(os.path.normpath(Path(str(root))))
    if candidate == base or base in candidate.parents:
        return None
    return candidate


def search_target(ws: Any, path: str) -> str:
    outside = outside_host_path(ws, path)
    return str(outside) if outside is not None else workspace_path(ws, path)


def read_host_path(context: ToolContext | None, path: str) -> Path | None:
    host = host_path(context, path)
    if host is not None or context is None:
        return host
    return outside_host_path(context.workspace, path)


def read_text(ws: Any, path: str, context: ToolContext | None = None) -> str | None:
    host = read_host_path(context, path)
    if host is not None:
        try:
            return host.read_text(encoding="utf-8").replace("\r\n", "\n")
        except OSError:
            return None
    try:
        content: str = ws.read_file(path)
    except WorkspaceNotFound:
        return None
    return content.replace("\r\n", "\n")


def read_state_key(context: ToolContext, path: str) -> str:
    host = read_host_path(context, path)
    if host is not None:
        return str(host)
    return workspace_path(context.workspace, path)


def write_text(ws: Any, path: str, content: str, context: ToolContext) -> None:
    host = host_path(context, path)
    if host is None:
        ws.write_file(path, content)
        return
    host.parent.mkdir(parents=True, exist_ok=True)
    host.write_text(content, encoding="utf-8")


def file_history_path(context: ToolContext, path: str) -> str | None:
    host = host_path(context, path)
    if host is not None:
        return str(host)
    root = getattr(context.workspace, "root", None)
    if root is None:
        return None
    relative = workspace_path(context.workspace, path)
    return str(Path(str(root))) if relative == "." else str(Path(str(root)) / relative)


async def track_file_history_edit(context: ToolContext, path: str) -> None:
    bootstrap = context.get_app_state().bootstrap
    if not file_history_enabled(bootstrap):
        return
    full_file_path = file_history_path(context, path)
    if full_file_path is None or context.parent_message is None:
        return
    message_id = ensure_message_uuid(context.parent_message, lambda: str(uuid.uuid4()))
    store = context.transcript_store
    record = getattr(store, "record_file_history_snapshot", None) if store is not None else None
    await file_history_track_edit(context.update_file_history_state, full_file_path, message_id, bootstrap, record)


def check_read_before_write(
    context: ToolContext, path: str, current: str, not_read_code: int, modified_code: int
) -> ValidationResult:
    state = context.read_file_state.get(read_state_key(context, path))
    if state is None or state.is_partial_view:
        return invalid(FILE_NOT_READ_ERROR, not_read_code)
    if state.content != current:
        return invalid(FILE_MODIFIED_SINCE_READ_ERROR, modified_code)
    return VALID


def is_stale(context: ToolContext, path: str, current: str | None) -> bool:
    if current is None:
        return False
    state = context.read_file_state.get(read_state_key(context, path))
    return state is None or state.content != current


def activate_conditional_skills(context: ToolContext, file_path: str) -> None:
    registry = context.skill_registry
    if registry is not None and read_host_path(context, file_path) is None:
        registry.activate_conditional_skills_for_paths([workspace_path(context.workspace, file_path)], "")


def record_write(context: ToolContext, path: str, content: str) -> None:
    context.read_file_state[read_state_key(context, path)] = FileState(content=content)


def path_kind(ws: Any, path: str) -> str | None:
    outside = outside_host_path(ws, path or ".")
    if outside is not None:
        return "dir" if outside.is_dir() else "file" if outside.exists() else None
    normalized = workspace_path(ws, path or ".")
    if normalized == ".":
        return "dir"
    if not ws.exists(normalized):
        return None
    parent = normalized.rsplit("/", 1)[0] if "/" in normalized else "."
    for entry in ws.list_files(parent, depth=1):
        if entry.path == normalized:
            return "dir" if entry.is_dir else "file"
    return "file"


def is_non_negative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def file_path_permission_matcher(args: Mapping[str, Any]) -> Callable[[str], bool]:
    path = str(args.get("file_path", ""))
    return lambda pattern: match_wildcard_pattern(pattern, path)


def search_pattern_permission_matcher(args: Mapping[str, Any]) -> Callable[[str], bool]:
    searched = str(args.get("pattern", ""))
    return lambda rule: match_wildcard_pattern(rule, searched)


def is_persisted_result_path(path: str) -> bool:
    try:
        candidate = Path(path).expanduser().resolve()
    except (OSError, ValueError):
        return False
    root = (config_home() / "projects").resolve()
    return root in candidate.parents and candidate.parent.name == TOOL_RESULTS_SUBDIR
