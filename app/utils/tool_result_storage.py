from __future__ import annotations

import logging
import math
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.tool import ContentReplacementState

from app.constants.tool_limits import (
    DEFAULT_MAX_RESULT_SIZE_CHARS,
    MAX_TOOL_RESULT_BYTES,
    MAX_TOOL_RESULTS_PER_MESSAGE_CHARS,
)

logger = logging.getLogger(__name__)


PREVIEW_SIZE_BYTES = 2000

PERSISTED_OUTPUT_TAG = "<persisted-output>"
PERSISTED_OUTPUT_CLOSING_TAG = "</persisted-output>"

TOOL_RESULTS_SUBDIR = "tool-results"

MAX_SANITIZED_LENGTH = 200

_NON_ALNUM = re.compile(r"[^a-zA-Z0-9]")
_UNSAFE_IN_FILENAME = re.compile(r"[^A-Za-z0-9._-]")


def config_home() -> Path:
    override = os.environ.get("TDDAGENTS_CONFIG_DIR")
    return Path(override) if override else Path.home() / ".tddagents"


def sanitize_path(name: str) -> str:
    sanitized = _NON_ALNUM.sub("-", name)
    if len(sanitized) > MAX_SANITIZED_LENGTH:
        import hashlib

        digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
        sanitized = f"{sanitized[:MAX_SANITIZED_LENGTH]}-{digest}"
    return sanitized


def safe_file_stem(tool_use_id: str) -> str:
    cleaned = _UNSAFE_IN_FILENAME.sub("-", tool_use_id).lstrip(".")
    return cleaned[:MAX_SANITIZED_LENGTH] or "result"


def tool_results_dir(run_id: str, working_directory: str | Path) -> Path:
    return (
        config_home()
        / "projects"
        / sanitize_path(str(working_directory))
        / sanitize_path(run_id)
        / TOOL_RESULTS_SUBDIR
    )


def get_persistence_threshold(declared_max_result_size_chars: float) -> float:
    if not math.isfinite(declared_max_result_size_chars):
        return declared_max_result_size_chars
    return min(declared_max_result_size_chars, DEFAULT_MAX_RESULT_SIZE_CHARS)


def format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} bytes"
    for unit in ("KB", "MB", "GB"):
        size = size_bytes / 1024
        size_bytes = int(size_bytes / 1024)
        if size < 1024 or unit == "GB":
            rendered = f"{size:.1f}".removesuffix(".0")
            return f"{rendered}{unit}"
    return f"{size_bytes} bytes"


def generate_preview(content: str, max_bytes: int = PREVIEW_SIZE_BYTES) -> tuple[str, bool]:
    if len(content) <= max_bytes:
        return content, False
    head = content[:max_bytes]
    last_newline = head.rfind("\n")
    cut = last_newline if last_newline > max_bytes * 0.5 else max_bytes
    return content[:cut], True


def build_large_tool_result_message(
    original_size: int, filepath: Path | str, preview: str, has_more: bool
) -> str:
    message = f"{PERSISTED_OUTPUT_TAG}\n"
    message += (
        f"Output too large ({format_file_size(original_size)}). "
        f"Full output saved to: {filepath}\n\n"
    )
    message += f"Preview (first {format_file_size(PREVIEW_SIZE_BYTES)}):\n"
    message += preview
    message += "\n...\n" if has_more else "\n"
    message += PERSISTED_OUTPUT_CLOSING_TAG
    return message


def persist_tool_result(
    content: str, tool_use_id: str, run_id: str, working_directory: str | Path
) -> Path | None:
    directory = tool_results_dir(run_id, working_directory)
    filepath = directory / f"{safe_file_stem(tool_use_id)}.txt"
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("Could not create the tool-result store for %s: %s", tool_use_id, exc)
        return None

    try:
        with open(filepath, "x", encoding="utf-8") as handle:
            handle.write(content)
    except FileExistsError:
        return filepath
    except OSError as exc:
        logger.warning("Could not persist tool result %s: %s", tool_use_id, exc)
        return None
    return filepath


def maybe_persist_large_result(
    content: str,
    *,
    tool_name: str,
    tool_use_id: str,
    run_id: str,
    working_directory: str | Path,
    max_result_size_chars: float = MAX_TOOL_RESULT_BYTES,
) -> str:
    if not content.strip():
        return f"({tool_name} completed with no output)"

    threshold = get_persistence_threshold(max_result_size_chars)
    size = len(content)
    if size <= threshold:
        return content

    filepath = persist_tool_result(content, tool_use_id, run_id, working_directory)
    if filepath is None:
        return content

    preview, has_more = generate_preview(content)
    return build_large_tool_result_message(size, filepath, preview, has_more)


@dataclass(frozen=True, slots=True)
class ToolResultReplacementRecord:
    tool_use_id: str
    replacement: str


@dataclass(frozen=True, slots=True)
class _Candidate:
    tool_use_id: str
    content: Any
    size: int


def get_per_message_budget_limit() -> int:
    return MAX_TOOL_RESULTS_PER_MESSAGE_CHARS


def _is_content_already_compacted(content: Any) -> bool:
    return isinstance(content, str) and content.startswith(PERSISTED_OUTPUT_TAG)


def _has_image_block(content: Any) -> bool:
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "image" for b in content)


def _content_size(content: Any) -> int:
    if isinstance(content, str):
        return len(content)
    return sum(len(str(b.get("text", ""))) for b in content if isinstance(b, dict) and b.get("type") == "text")


def _candidates_from(message: Any) -> list[_Candidate]:
    content = getattr(message, "content", None)
    if not content or _is_content_already_compacted(content) or _has_image_block(content):
        return []
    return [_Candidate(str(message.tool_call_id), content, _content_size(content))]


def _collect_candidates_by_message(messages: Sequence[Any]) -> list[list[_Candidate]]:
    groups: list[list[_Candidate]] = []
    current: list[_Candidate] = []
    seen: set[str] = set()
    for message in messages:
        kind = getattr(message, "type", None)
        if kind == "tool":
            current.extend(_candidates_from(message))
        elif kind == "ai":
            message_id = getattr(message, "id", None)
            if not message_id or message_id not in seen:
                if current:
                    groups.append(current)
                current = []
                if message_id:
                    seen.add(message_id)
    if current:
        groups.append(current)
    return groups


def _tool_name_map(messages: Sequence[Any]) -> dict[str, str]:
    names: dict[str, str] = {}
    for message in messages:
        if getattr(message, "type", None) != "ai":
            continue
        for call in getattr(message, "tool_calls", None) or ():
            names[str(call.get("id"))] = str(call.get("name"))
    return names


def _select_fresh_to_replace(fresh: list[_Candidate], frozen_size: int, limit: int) -> list[_Candidate]:
    selected: list[_Candidate] = []
    remaining = frozen_size + sum(c.size for c in fresh)
    for candidate in sorted(fresh, key=lambda c: c.size, reverse=True):
        if remaining <= limit:
            break
        selected.append(candidate)
        remaining -= candidate.size
    return selected


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(str(b.get("text", "")) for b in content if isinstance(b, dict) and b.get("type") == "text")


def _build_replacement(candidate: _Candidate, run_id: str, working_directory: str | Path) -> str | None:
    text = _content_text(candidate.content)
    filepath = persist_tool_result(text, candidate.tool_use_id, run_id, working_directory)
    if filepath is None:
        return None
    preview, has_more = generate_preview(text)
    return build_large_tool_result_message(len(text), filepath, preview, has_more)


def _replace_tool_result_contents(messages: Sequence[Any], replacements: dict[str, str]) -> list[Any]:
    out: list[Any] = []
    for message in messages:
        replacement = (
            replacements.get(str(getattr(message, "tool_call_id", "")))
            if getattr(message, "type", None) == "tool"
            else None
        )
        out.append(message if replacement is None else message.model_copy(update={"content": replacement}))
    return out


def enforce_tool_result_budget(
    messages: Sequence[Any],
    state: ContentReplacementState,
    *,
    run_id: str,
    working_directory: str | Path,
    skip_tool_names: frozenset[str] = frozenset(),
) -> tuple[list[Any], list[ToolResultReplacementRecord]]:
    names = _tool_name_map(messages) if skip_tool_names else {}
    limit = get_per_message_budget_limit()
    replacements: dict[str, str] = {}
    to_persist: list[_Candidate] = []

    for candidates in _collect_candidates_by_message(messages):
        fresh: list[_Candidate] = []
        frozen: list[_Candidate] = []
        for candidate in candidates:
            prior = state.replacements.get(candidate.tool_use_id)
            if prior is not None:
                replacements[candidate.tool_use_id] = prior
            elif candidate.tool_use_id in state.seen_ids:
                frozen.append(candidate)
            else:
                fresh.append(candidate)
        if not fresh:
            state.seen_ids.update(c.tool_use_id for c in candidates)
            continue
        skipped = [c for c in fresh if names.get(c.tool_use_id, "") in skip_tool_names]
        state.seen_ids.update(c.tool_use_id for c in skipped)
        eligible = [c for c in fresh if names.get(c.tool_use_id, "") not in skip_tool_names]
        frozen_size = sum(c.size for c in frozen)
        fresh_size = sum(c.size for c in eligible)
        selected = _select_fresh_to_replace(eligible, frozen_size, limit) if frozen_size + fresh_size > limit else []
        selected_ids = {c.tool_use_id for c in selected}
        state.seen_ids.update(c.tool_use_id for c in candidates if c.tool_use_id not in selected_ids)
        to_persist.extend(selected)

    if not replacements and not to_persist:
        return list(messages), []

    newly: list[ToolResultReplacementRecord] = []
    for candidate in to_persist:
        state.seen_ids.add(candidate.tool_use_id)
        replacement = _build_replacement(candidate, run_id, working_directory)
        if replacement is None:
            continue
        replacements[candidate.tool_use_id] = replacement
        state.replacements[candidate.tool_use_id] = replacement
        newly.append(ToolResultReplacementRecord(tool_use_id=candidate.tool_use_id, replacement=replacement))

    if not replacements:
        return list(messages), []
    if newly:
        logger.debug("Per-message budget: persisted %d tool results", len(newly))
    return _replace_tool_result_contents(messages, replacements), newly


def apply_tool_result_budget(
    messages: Sequence[Any],
    state: ContentReplacementState | None,
    *,
    run_id: str,
    working_directory: str | Path,
    skip_tool_names: frozenset[str] = frozenset(),
) -> list[Any]:
    if state is None:
        return list(messages)
    out, _ = enforce_tool_result_budget(
        messages, state, run_id=run_id, working_directory=working_directory, skip_tool_names=skip_tool_names
    )
    return out


def reconstruct_content_replacement_state(
    messages: Sequence[Any], records: Sequence[ToolResultReplacementRecord]
) -> ContentReplacementState:
    from app.tool import ContentReplacementState

    candidate_ids = {c.tool_use_id for group in _collect_candidates_by_message(messages) for c in group}
    state = ContentReplacementState(seen_ids=set(candidate_ids))
    for record in records:
        if record.tool_use_id in candidate_ids:
            state.replacements[record.tool_use_id] = record.replacement
    return state


def provision_content_replacement_state(
    initial_messages: Sequence[Any] | None = None,
    initial_replacements: Sequence[ToolResultReplacementRecord] | None = None,
    *,
    enabled: bool = False,
) -> ContentReplacementState | None:
    from app.tool import ContentReplacementState

    if not enabled:
        return None
    if initial_messages is not None:
        return reconstruct_content_replacement_state(initial_messages, initial_replacements or [])
    return ContentReplacementState()


__all__ = [
    "PERSISTED_OUTPUT_CLOSING_TAG",
    "PERSISTED_OUTPUT_TAG",
    "PREVIEW_SIZE_BYTES",
    "TOOL_RESULTS_SUBDIR",
    "ToolResultReplacementRecord",
    "apply_tool_result_budget",
    "build_large_tool_result_message",
    "config_home",
    "enforce_tool_result_budget",
    "format_file_size",
    "generate_preview",
    "get_per_message_budget_limit",
    "get_persistence_threshold",
    "maybe_persist_large_result",
    "persist_tool_result",
    "provision_content_replacement_state",
    "reconstruct_content_replacement_state",
    "safe_file_stem",
    "sanitize_path",
    "tool_results_dir",
]
