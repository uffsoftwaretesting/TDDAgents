from __future__ import annotations

from pathlib import Path

from app.constants.product import CLI_COMMAND
from app.services.plugins.plugin_operations import PLUGIN_CLI
from app.skills.bundled_skills import BundledSkillContext, BundledSkillDefinition
from app.utils.frontmatter_parser import render_prompt

SKILL_NAME = "update-config"
SKILL_DIR = Path(__file__).resolve().parents[2] / "prompts" / "skills" / SKILL_NAME

HOOKS_ONLY_PREFIX = "[hooks-only]"


def _read(name: str) -> str:
    return (SKILL_DIR / name).read_text(encoding="utf-8")


SETTINGS_EXAMPLES_DOCS = render_prompt(_read("settings_examples_docs.md"), {"PLUGIN_CLI": PLUGIN_CLI},
                                       strip_comments=False)
HOOKS_DOCS = _read("hooks_docs.md")
HOOK_VERIFICATION_FLOW = _read("hook_verification_flow.md")
UPDATE_CONFIG_PROMPT = render_prompt(
    _read("prompt.md"),
    {
        "CLI_COMMAND": CLI_COMMAND,
        "SETTINGS_EXAMPLES_DOCS": SETTINGS_EXAMPLES_DOCS,
        "HOOKS_DOCS": HOOKS_DOCS,
        "HOOK_VERIFICATION_FLOW": HOOK_VERIFICATION_FLOW,
    },
    strip_comments=False,
)

DESCRIPTION = (
    "Use this skill to configure the TDDAgents harness via settings.json. Automated behaviors (\"from now on "
    "when X\", \"each time X\", \"whenever X\", \"before/after X\") require hooks configured in settings.json - "
    "the harness executes these, not TDDAgents, so memory/preferences cannot fulfill them. Also use for: "
    "permissions (\"allow X\", \"add permission\", \"move permission to\"), hook troubleshooting, or any changes "
    "to settings.json/settings.local.json files. Examples: \"allow npm commands\", \"add bq permission to global "
    "settings\", \"move permission to user settings\", \"when TDDAgents stops show X\"."
)


def generate_settings_schema() -> str:
    from app.utils.settings import schema_output

    return schema_output.generate_settings_schema()


def get_prompt_for_command(args: str, context: BundledSkillContext) -> str:
    if args.startswith(HOOKS_ONLY_PREFIX):
        request = args[len(HOOKS_ONLY_PREFIX):].strip()
        prompt = HOOKS_DOCS + "\n\n" + HOOK_VERIFICATION_FLOW
        if request:
            prompt += f"\n\n## Task\n\n{request}"
        return prompt

    prompt = UPDATE_CONFIG_PROMPT
    prompt += f"\n\n## Full Settings JSON Schema\n\n```json\n{generate_settings_schema()}\n```"
    if args:
        prompt += f"\n\n## User Request\n\n{args}"
    return prompt


def update_config_skill() -> BundledSkillDefinition:
    return BundledSkillDefinition(
        name=SKILL_NAME,
        description=DESCRIPTION,
        allowed_tools=("ReadFile",),
        user_invocable=True,
        get_prompt_for_command=get_prompt_for_command,
    )


__all__ = [
    "DESCRIPTION",
    "HOOKS_DOCS",
    "HOOKS_ONLY_PREFIX",
    "HOOK_VERIFICATION_FLOW",
    "SETTINGS_EXAMPLES_DOCS",
    "SKILL_DIR",
    "SKILL_NAME",
    "UPDATE_CONFIG_PROMPT",
    "generate_settings_schema",
    "get_prompt_for_command",
    "update_config_skill",
]
