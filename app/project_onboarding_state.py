from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from app.components.logo_v2.feed import FeedConfig, FeedLine
from app.utils.tddagentsmd import MEMORY_FILE_NAME
from app.utils.config import ProjectConfig, get_current_project_config, save_current_project_config
from app.utils.file import is_dir_empty

HAS_COMPLETED_PROJECT_ONBOARDING = "hasCompletedProjectOnboarding"
PROJECT_ONBOARDING_SEEN_COUNT = "projectOnboardingSeenCount"

MAX_PROJECT_ONBOARDING_SEEN_COUNT = 4

PROJECT_ONBOARDING_FEED_TITLE = "Tips for getting started"
HOME_DIRECTORY_WARNING = (
    "Note: You have launched TDDAgents in your home directory. For the best experience, launch it in a "
    "project directory instead."
)
TICK = "✔"


@dataclass(frozen=True)
class Step:
    key: str
    text: str
    is_complete: bool
    is_completable: bool
    is_enabled: bool


def get_steps(cwd: str | Path) -> list[Step]:
    has_claude_md = (Path(cwd) / MEMORY_FILE_NAME).exists()
    is_workspace_dir_empty = is_dir_empty(cwd)
    return [
        Step(key="workspace", text="Ask TDDAgents to create a new app or clone a repository",
             is_complete=False, is_completable=True, is_enabled=is_workspace_dir_empty),
        Step(key="claudemd", text=f"Run /init to create a {MEMORY_FILE_NAME} file with instructions for "
             "TDDAgents", is_complete=has_claude_md, is_completable=True, is_enabled=not is_workspace_dir_empty),
    ]


def is_project_onboarding_complete(cwd: str | Path) -> bool:
    return all(step.is_complete for step in get_steps(cwd) if step.is_completable and step.is_enabled)


def maybe_mark_project_onboarding_complete(cwd: str | Path) -> None:
    if get_current_project_config(cwd).get(HAS_COMPLETED_PROJECT_ONBOARDING):
        return
    if is_project_onboarding_complete(cwd):
        save_current_project_config(cwd, lambda current: {**current, HAS_COMPLETED_PROJECT_ONBOARDING: True})


def _seen_count(config: ProjectConfig) -> int:
    count = config.get(PROJECT_ONBOARDING_SEEN_COUNT)
    return count if isinstance(count, int) else 0


def should_show_project_onboarding(cwd: str | Path) -> bool:
    config = get_current_project_config(cwd)
    if (config.get(HAS_COMPLETED_PROJECT_ONBOARDING) or _seen_count(config) >= MAX_PROJECT_ONBOARDING_SEEN_COUNT
            or os.environ.get("IS_DEMO")):
        return False
    return not is_project_onboarding_complete(cwd)


def increment_project_onboarding_seen_count(cwd: str | Path) -> None:
    save_current_project_config(
        cwd, lambda current: {**current, PROJECT_ONBOARDING_SEEN_COUNT: _seen_count(current) + 1})


def create_project_onboarding_feed(steps: list[Step], cwd: str | Path, home: str | Path | None = None) -> FeedConfig:
    enabled = sorted((s for s in steps if s.is_enabled), key=lambda s: s.is_complete)
    lines = [f"{TICK} {s.text}" if s.is_complete else s.text for s in enabled]
    if Path(cwd) == Path(home if home is not None else Path.home()):
        lines.append(HOME_DIRECTORY_WARNING)
    return FeedConfig(title=PROJECT_ONBOARDING_FEED_TITLE, lines=tuple(FeedLine(text) for text in lines))


__all__ = [
    "HAS_COMPLETED_PROJECT_ONBOARDING",
    "HOME_DIRECTORY_WARNING",
    "MAX_PROJECT_ONBOARDING_SEEN_COUNT",
    "PROJECT_ONBOARDING_FEED_TITLE",
    "PROJECT_ONBOARDING_SEEN_COUNT",
    "Step",
    "create_project_onboarding_feed",
    "get_steps",
    "increment_project_onboarding_seen_count",
    "is_project_onboarding_complete",
    "maybe_mark_project_onboarding_complete",
    "should_show_project_onboarding",
]
