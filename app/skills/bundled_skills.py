from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.utils.permissions.filesystem import get_bundled_skills_root

logger = logging.getLogger(__name__)

SKILL_FILE = "SKILL.md"


@dataclass(frozen=True)
class BundledSkillContext:
    cwd: str
    session_id: str = ""


@dataclass(frozen=True)
class BundledSkillDefinition:
    name: str
    description: str
    get_prompt_for_command: Callable[[str, BundledSkillContext], str]
    when_to_use: str | None = None
    argument_hint: str | None = None
    allowed_tools: tuple[str, ...] = ()
    model: str | None = None
    disable_model_invocation: bool = False
    user_invocable: bool = True
    hooks: dict[str, Any] | None = None
    context: str | None = None
    agent: str | None = None
    files: Mapping[str, str] | None = None


_bundled_skills: list[BundledSkillDefinition] = []


def register_bundled_skill(definition: BundledSkillDefinition) -> None:
    _bundled_skills.append(definition)


def get_bundled_skills() -> list[BundledSkillDefinition]:
    return list(_bundled_skills)


def clear_bundled_skills() -> None:
    _bundled_skills.clear()


def prepend_base_dir(prompt: str, base_dir: str) -> str:
    return f"Base directory for this skill: {base_dir}\n\n{prompt}"


_SAFE_WRITE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
_extracted: dict[str, str | None] = {}
_lock = threading.Lock()


def get_bundled_skill_extract_dir(skill_name: str) -> str:
    return os.path.join(get_bundled_skills_root(), skill_name)


def bundled_skill_files(source_dir: str) -> dict[str, str]:
    root = Path(source_dir)
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_file() and relative != SKILL_FILE and "__pycache__" not in path.parts:
            files[relative] = path.read_text(encoding="utf-8")
    return files


def resolve_skill_file_path(base_dir: str, rel_path: str) -> str:
    normalized = os.path.normpath(rel_path)
    if os.path.isabs(normalized) or ".." in normalized.split(os.sep) or ".." in normalized.split("/"):
        raise ValueError(f"bundled skill file path escapes skill dir: {rel_path}")
    return os.path.join(base_dir, normalized)


def _safe_write_file(path: str, content: str) -> None:
    fd = os.open(path, _SAFE_WRITE_FLAGS, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)


def write_skill_files(directory: str, files: dict[str, str]) -> None:
    targets = [(resolve_skill_file_path(directory, rel), content) for rel, content in files.items()]
    for parent in sorted({os.path.dirname(target) for target, _ in targets}):
        os.makedirs(parent, mode=0o700, exist_ok=True)
    for target, content in targets:
        _safe_write_file(target, content)


def extract_bundled_skill_files(skill_name: str, source_dir: str) -> str | None:
    return _extract_once(skill_name, lambda: bundled_skill_files(source_dir))


def extract_bundled_skill_file_map(skill_name: str, files: Mapping[str, str]) -> str | None:
    return _extract_once(skill_name, lambda: dict(files))


def _extract_once(skill_name: str, load: Callable[[], dict[str, str]]) -> str | None:
    with _lock:
        if skill_name in _extracted:
            return _extracted[skill_name]
        directory = get_bundled_skill_extract_dir(skill_name)
        try:
            files = load()
            write_skill_files(directory, files)
            result: str | None = directory
        except (OSError, ValueError) as exc:
            logger.debug("Failed to extract bundled skill '%s' to %s: %s", skill_name, directory, exc)
            result = None
        _extracted[skill_name] = result
        return result


def clear_extracted_bundled_skills() -> None:
    with _lock:
        _extracted.clear()


__all__ = [
    "BundledSkillContext",
    "BundledSkillDefinition",
    "bundled_skill_files",
    "clear_bundled_skills",
    "clear_extracted_bundled_skills",
    "extract_bundled_skill_file_map",
    "extract_bundled_skill_files",
    "get_bundled_skill_extract_dir",
    "get_bundled_skills",
    "prepend_base_dir",
    "register_bundled_skill",
    "resolve_skill_file_path",
    "write_skill_files",
]
