from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from app.project_onboarding_state import maybe_mark_project_onboarding_complete
from app.services.plugins.plugin_operations import PLUGIN_CLI
from app.skills.load_skills_dir import SkillCommand
from app.tools.bash_tool.bash_security import is_env_truthy
from app.utils.frontmatter_parser import render_prompt

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts" / "commands" / "init"

NEW_INIT_ENV = "TDDAGENTS_NEW_INIT"

NEW_INIT_DESCRIPTION = "Initialize new TDDAGENTS.md file(s) and optional skills/hooks with codebase documentation"
OLD_INIT_DESCRIPTION = "Initialize a new TDDAGENTS.md file with codebase documentation"

INIT_PROGRESS_MESSAGE = "analyzing your codebase"


def _read(name: str) -> str:
    return (PROMPTS_DIR / name).read_text(encoding="utf-8").removesuffix("\n")


OLD_INIT_PROMPT = _read("old_init.md")
NEW_INIT_PROMPT = render_prompt(_read("new_init.md"), {"PLUGIN_CLI": PLUGIN_CLI}, strip_comments=False)


def is_new_init_enabled() -> bool:
    return is_env_truthy(os.environ.get(NEW_INIT_ENV))


def get_init_description() -> str:
    return NEW_INIT_DESCRIPTION if is_new_init_enabled() else OLD_INIT_DESCRIPTION


@dataclass(frozen=True)
class InitCommand(SkillCommand):
    cwd: str = ""

    def prompt_for_command(self, args: str, session_id: str = "") -> str:
        maybe_mark_project_onboarding_complete(self.cwd)
        return NEW_INIT_PROMPT if is_new_init_enabled() else OLD_INIT_PROMPT


def init_command(cwd: str | Path) -> InitCommand:
    return InitCommand(
        name="init",
        description=get_init_description(),
        markdown_content="",
        source="builtin",
        loaded_from=None,
        skill_root=None,
        progress_message=INIT_PROGRESS_MESSAGE,
        cwd=str(cwd),
    )


__all__ = [
    "INIT_PROGRESS_MESSAGE",
    "NEW_INIT_DESCRIPTION",
    "NEW_INIT_ENV",
    "NEW_INIT_PROMPT",
    "OLD_INIT_DESCRIPTION",
    "OLD_INIT_PROMPT",
    "PROMPTS_DIR",
    "InitCommand",
    "get_init_description",
    "init_command",
    "is_new_init_enabled",
]
