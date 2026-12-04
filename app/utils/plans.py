from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.utils.words import generate_word_slug

logger = logging.getLogger(__name__)

MAX_SLUG_RETRIES = 10

PLAN_SLUG_FILE_NAME = "plan-slug"


def get_plans_directory(settings: Mapping[str, Any], project_root: str | Path, config_home: str | Path) -> Path:
    configured = settings.get("plansDirectory")
    default = Path(config_home) / "plans"
    path = default
    if isinstance(configured, str) and configured:
        root = os.path.normpath(os.path.abspath(project_root))
        resolved = os.path.normpath(os.path.join(root, configured))
        if resolved == root or resolved.startswith(root + os.sep):
            path = Path(resolved)
        else:
            logger.error("plansDirectory must be within project root: %s", configured)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        logger.exception("Could not create the plans directory %s", path)
    return path


def new_plan_slug(directory: Path, generate: Callable[[], str] = generate_word_slug) -> str:
    slug = ""
    for _ in range(MAX_SLUG_RETRIES):
        slug = generate()
        if not (directory / f"{slug}.md").exists():
            break
    return slug


@dataclass(frozen=True, slots=True)
class SessionPlans:
    directory: Path
    slug: str

    def file_path(self, agent_id: str | None = None) -> Path:
        name = f"{self.slug}.md" if not agent_id else f"{self.slug}-agent-{agent_id}.md"
        return self.directory / name

    def read(self, agent_id: str | None = None) -> str | None:
        try:
            return self.file_path(agent_id).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def is_session_plan_file(self, absolute_path: str) -> bool:
        normalized = os.path.normpath(absolute_path)
        return normalized.startswith(str(self.directory / self.slug)) and normalized.endswith(".md")


def load_session_plans(
    session_dir: str | Path,
    settings: Mapping[str, Any],
    project_root: str | Path,
    config_home: str | Path,
    generate: Callable[[], str] = generate_word_slug,
) -> SessionPlans:
    directory = get_plans_directory(settings, project_root, config_home)
    sidecar = Path(session_dir) / PLAN_SLUG_FILE_NAME
    try:
        slug = sidecar.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        slug = ""
    if not slug:
        slug = new_plan_slug(directory, generate)
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(slug, encoding="utf-8")
    return SessionPlans(directory=directory, slug=slug)


def session_plan_target(context: Any, raw_path: str) -> str | None:
    plans = getattr(context, "session_plans", None)
    expanded = os.path.expanduser(str(raw_path or ""))
    if plans is None or not os.path.isabs(expanded):
        return None
    normalized = os.path.normpath(expanded)
    return normalized if plans.is_session_plan_file(normalized) else None


def copy_plan_for_fork(source_session_dir: str | Path, target_session_dir: str | Path, plans_dir: str | Path,
                       generate: Callable[[], str] = generate_word_slug) -> bool:
    import shutil

    try:
        slug = (Path(source_session_dir) / PLAN_SLUG_FILE_NAME).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return False
    original = Path(plans_dir) / f"{slug}.md"
    if not slug or not original.exists():
        return False
    new_slug = new_plan_slug(Path(plans_dir), generate)
    sidecar = Path(target_session_dir) / PLAN_SLUG_FILE_NAME
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(new_slug, encoding="utf-8")
    shutil.copyfile(original, Path(plans_dir) / f"{new_slug}.md")
    return True


__all__ = [
    "MAX_SLUG_RETRIES",
    "PLAN_SLUG_FILE_NAME",
    "SessionPlans",
    "copy_plan_for_fork",
    "get_plans_directory",
    "load_session_plans",
    "new_plan_slug",
    "session_plan_target",
]
