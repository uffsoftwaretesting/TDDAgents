from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pathspec
import yaml

from app.skills.bundled_skills import (
    BundledSkillContext,
    BundledSkillDefinition,
    extract_bundled_skill_file_map,
    get_bundled_skill_extract_dir,
    get_bundled_skills,
    prepend_base_dir,
)
from app.utils.argument_substitution import parse_argument_names, substitute_arguments
from app.utils.model.model import parse_user_specified_model
from app.utils.settings.settings import MANAGED_DIR, parse_tool_list_from_cli
from app.utils.tool_result_storage import config_home

SKILL_DIR_PLACEHOLDER = "${TDDAGENTS_SKILL_DIR}"
SESSION_ID_PLACEHOLDER = "${TDDAGENTS_SESSION_ID}"


@dataclass(frozen=True)
class SkillCommand:
    name: str
    description: str
    markdown_content: str
    source: str
    loaded_from: str | None
    skill_root: str | None
    display_name: str | None = None
    has_user_specified_description: bool = False
    allowed_tools: tuple[str, ...] = ()
    argument_hint: str | None = None
    argument_names: tuple[str, ...] = ()
    when_to_use: str | None = None
    version: str | None = None
    model: str | None = None
    disable_model_invocation: bool = False
    user_invocable: bool = True
    context: str | None = None
    agent: str | None = None
    paths: tuple[str, ...] | None = None
    hooks: dict[str, Any] | None = None
    progress_message: str = "running"
    bundled_source_dir: str | None = None
    get_prompt: Callable[[str, str], str] | None = None

    @property
    def is_hidden(self) -> bool:
        return not self.user_invocable

    @property
    def content_length(self) -> int:
        return len(self.markdown_content)

    def user_facing_name(self) -> str:
        return self.display_name or self.name

    def prompt_for_command(self, args: str, session_id: str = "") -> str:
        if self.get_prompt is not None:
            return self.get_prompt(args, session_id)
        root = self.skill_root
        if self.bundled_source_dir is not None:
            from app.skills.bundled_skills import extract_bundled_skill_files

            root = extract_bundled_skill_files(self.name, self.bundled_source_dir)
        content = prepend_base_dir(self.markdown_content, root) if root else self.markdown_content
        content = substitute_arguments(content, args, True, self.argument_names)
        if root:
            content = content.replace(SKILL_DIR_PLACEHOLDER, root)
        return content.replace(SESSION_ID_PLACEHOLDER, session_id)


def create_bundled_skill_command(definition: BundledSkillDefinition, cwd: str) -> SkillCommand:
    files = definition.files

    def get_prompt(args: str, session_id: str) -> str:
        prompt = definition.get_prompt_for_command(args, BundledSkillContext(cwd=cwd, session_id=session_id))
        if not files:
            return prompt
        extracted = extract_bundled_skill_file_map(definition.name, files)
        return prompt if extracted is None else prepend_base_dir(prompt, extracted)

    return SkillCommand(
        name=definition.name,
        description=definition.description,
        markdown_content="",
        source="bundled",
        loaded_from="bundled",
        skill_root=get_bundled_skill_extract_dir(definition.name) if files else None,
        has_user_specified_description=True,
        allowed_tools=definition.allowed_tools,
        argument_hint=definition.argument_hint,
        when_to_use=definition.when_to_use,
        model=definition.model,
        disable_model_invocation=definition.disable_model_invocation,
        user_invocable=definition.user_invocable,
        context=definition.context,
        agent=definition.agent,
        hooks=definition.hooks,
        get_prompt=get_prompt,
    )


logger = logging.getLogger(__name__)

BUNDLED_SKILLS_DIR = Path(__file__).resolve().parents[1] / "prompts" / "skills"

SKILL_FILE = "SKILL.md"
PROJECT_SKILLS_SUBDIR = Path(".tddagents") / "skills"
DISABLE_POLICY_SKILLS_ENV = "TDDAGENTS_DISABLE_POLICY_SKILLS"

_TRUTHY = ("1", "true", "yes", "on")
_HEADING = re.compile(r"^#+\s+(.+)$")


def parse_frontmatter(content: str) -> tuple[dict[str, Any], str]:
    if not content.startswith("---"):
        return {}, content
    parts = content.split("---", 2)
    if len(parts) < 3:
        return {}, content
    body = parts[2].lstrip("\n")
    try:
        data = yaml.safe_load(parts[1])
    except yaml.YAMLError as exc:
        logger.warning("Invalid skill frontmatter: %s", exc)
        return {}, body
    return (data if isinstance(data, dict) else {}), body


def coerce_description_to_string(value: Any, component_name: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, (int, float, bool)):
        return str(value)
    logger.warning("Description invalid for %s - omitting", component_name)
    return None


def extract_description_from_markdown(content: str, default_description: str = "Custom item") -> str:
    for line in content.split("\n"):
        trimmed = line.strip()
        if trimmed:
            heading = _HEADING.match(trimmed)
            text = heading.group(1) if heading else trimmed
            return text[:97] + "..." if len(text) > 100 else text
    return default_description


def parse_boolean_frontmatter(value: Any) -> bool:
    return value is True or value == "true"


def parse_slash_command_tools_from_frontmatter(value: Any) -> tuple[str, ...]:
    if not value:
        return ()
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = [item for item in value if isinstance(item, str)]
    else:
        return ()
    parsed = parse_tool_list_from_cli(items)
    return ("*",) if "*" in parsed else tuple(parsed)


def parse_skill_paths(frontmatter: Mapping[str, Any]) -> tuple[str, ...] | None:
    if not frontmatter.get("paths"):
        return None
    from app.utils.tddagentsmd import split_path_in_frontmatter

    patterns = [p.removesuffix("/**") for p in split_path_in_frontmatter(frontmatter["paths"])]
    patterns = [p for p in patterns if p]
    if not patterns or all(p == "**" for p in patterns):
        return None
    return tuple(patterns)


def parse_skill_frontmatter_fields(
    frontmatter: Mapping[str, Any], markdown_content: str, resolved_name: str, fallback_label: str = "Skill"
) -> dict[str, Any]:
    validated = coerce_description_to_string(frontmatter.get("description"), resolved_name)
    model = frontmatter.get("model")
    return {
        "display_name": str(frontmatter["name"]) if frontmatter.get("name") is not None else None,
        "description": validated or extract_description_from_markdown(markdown_content, fallback_label),
        "has_user_specified_description": validated is not None,
        "allowed_tools": parse_slash_command_tools_from_frontmatter(frontmatter.get("allowed-tools")),
        "argument_hint": str(frontmatter["argument-hint"]) if frontmatter.get("argument-hint") is not None
        else None,
        "argument_names": tuple(parse_argument_names(frontmatter.get("arguments"))),
        "when_to_use": frontmatter.get("when_to_use"),
        "version": frontmatter.get("version"),
        "model": parse_user_specified_model(str(model)) if model and model != "inherit" else None,
        "disable_model_invocation": parse_boolean_frontmatter(frontmatter.get("disable-model-invocation")),
        "user_invocable": True if frontmatter.get("user-invocable") is None
        else parse_boolean_frontmatter(frontmatter["user-invocable"]),
        "hooks": frontmatter["hooks"] if isinstance(frontmatter.get("hooks"), dict) else None,
        "context": "fork" if frontmatter.get("context") == "fork" else None,
        "agent": frontmatter.get("agent"),
    }


def load_skills_from_skills_dir(
    base_path: Path, source: str, loaded_from: str = "skills"
) -> list[tuple[SkillCommand, Path]]:
    try:
        entries = sorted(base_path.iterdir())
    except OSError:
        return []
    results: list[tuple[SkillCommand, Path]] = []
    for entry in entries:
        if not entry.is_dir():
            continue
        skill_file = entry / SKILL_FILE
        try:
            content = skill_file.read_text(encoding="utf-8")
        except OSError:
            continue
        frontmatter, markdown = parse_frontmatter(content)
        fields = parse_skill_frontmatter_fields(frontmatter, markdown, entry.name)
        bundled = loaded_from == "bundled"
        if bundled:
            fields["has_user_specified_description"] = True
        results.append((
            SkillCommand(
                name=entry.name, markdown_content=markdown, source=source, loaded_from=loaded_from,
                skill_root=get_bundled_skill_extract_dir(entry.name) if bundled else str(entry),
                bundled_source_dir=str(entry) if bundled else None,
                paths=None if bundled else parse_skill_paths(frontmatter), **fields,
            ),
            skill_file,
        ))
    return results


def get_project_dirs_up_to_home(cwd: Path, home: Path | None = None) -> list[Path]:
    stop_at = (home if home is not None else Path.home()).resolve()
    current = cwd.resolve()
    dirs: list[Path] = []
    while current != stop_at:
        candidate = current / PROJECT_SKILLS_SUBDIR
        if candidate.is_dir():
            dirs.append(candidate)
        if (current / ".git").exists() or current.parent == current:
            break
        current = current.parent
    return dirs


def _file_identity(path: Path) -> str | None:
    try:
        return str(path.resolve(strict=True))
    except OSError:
        return None


class SkillRegistry:
    def __init__(self, commands: Iterable[SkillCommand], conditional: Iterable[SkillCommand] = (),
                 *, model: str | None = None) -> None:
        self._base = list(commands)
        self._plugin: list[SkillCommand] = []
        self._conditional = {c.name: c for c in conditional}
        self._dynamic: dict[str, SkillCommand] = {}
        self._built_in: list[SkillCommand] = []
        self.model = model
        self.sent_skill_names: dict[str | None, set[str]] = {}

    def set_plugin_commands(self, commands: Iterable[SkillCommand]) -> None:
        self._plugin = list(commands)

    def set_built_in_commands(self, commands: Iterable[SkillCommand]) -> None:
        self._built_in = list(commands)

    def plugin_commands(self) -> list[SkillCommand]:
        return list(self._plugin)

    def commands(self) -> list[SkillCommand]:
        base = [*self._base, *self._plugin]
        names = {c.name for c in base}
        return [*base, *(c for c in self._dynamic.values() if c.name not in names), *self._built_in]

    def find_command(self, name: str) -> SkillCommand | None:
        return next((c for c in self.commands() if name in (c.name, c.user_facing_name())), None)

    def get_skill_tool_commands(self) -> list[SkillCommand]:
        return [
            c for c in self.commands()
            if not c.disable_model_invocation
            and c.source != "builtin"
            and (c.loaded_from in ("bundled", "skills") or c.has_user_specified_description or bool(c.when_to_use))
        ]

    def activate_conditional_skills_for_paths(self, file_paths: Iterable[str], cwd: str) -> list[str]:
        activated: list[str] = []
        for name, skill in list(self._conditional.items()):
            spec = pathspec.GitIgnoreSpec.from_lines(skill.paths or ())
            for file_path in file_paths:
                relative = os.path.relpath(file_path, cwd) if os.path.isabs(file_path) else file_path
                if not relative or relative.startswith("..") or os.path.isabs(relative):
                    continue
                if spec.match_file(relative):
                    self._dynamic[name] = skill
                    del self._conditional[name]
                    activated.append(name)
                    logger.debug("[skills] Activated conditional skill '%s' (matched path: %s)", name, relative)
                    break
        return activated


def get_skill_registry(
    project_dir: Path | str,
    user_home: Path | str | None = None,
    managed_dir: Path | str | None = None,
    *,
    bundled_dir: Path | str = BUNDLED_SKILLS_DIR,
    model: str | None = None,
) -> SkillRegistry:
    home = Path(user_home) if user_home is not None else None
    user_dir = home / ".tddagents" / "skills" if home is not None else config_home() / "skills"
    policy_dir = Path(managed_dir if managed_dir is not None else MANAGED_DIR) / ".tddagents" / "skills"
    policy_off = os.environ.get(DISABLE_POLICY_SKILLS_ENV, "").strip().lower() in _TRUTHY
    code_built = [create_bundled_skill_command(d, str(project_dir)) for d in get_bundled_skills()]
    loaded = [
        *load_skills_from_skills_dir(Path(bundled_dir), "bundled", loaded_from="bundled"),
        *([] if policy_off else load_skills_from_skills_dir(policy_dir, "policySettings")),
        *load_skills_from_skills_dir(user_dir, "userSettings"),
        *(s for d in get_project_dirs_up_to_home(Path(project_dir), home) for s in
          load_skills_from_skills_dir(d, "projectSettings")),
    ]
    seen: dict[str, str] = {}
    base: list[SkillCommand] = list(code_built)
    conditional: list[SkillCommand] = []
    for skill, path in loaded:
        identity = _file_identity(path)
        if identity is not None and identity in seen:
            logger.debug("Skipping duplicate skill '%s' from %s (same file already loaded from %s)",
                         skill.name, skill.source, seen[identity])
            continue
        if identity is not None:
            seen[identity] = skill.source
        (conditional if skill.paths else base).append(skill)
    return SkillRegistry(base, conditional, model=model)


__all__ = [
    "BUNDLED_SKILLS_DIR",
    "SESSION_ID_PLACEHOLDER",
    "SKILL_DIR_PLACEHOLDER",
    "SkillCommand",
    "SkillRegistry",
    "coerce_description_to_string",
    "create_bundled_skill_command",
    "extract_description_from_markdown",
    "get_project_dirs_up_to_home",
    "get_skill_registry",
    "load_skills_from_skills_dir",
    "parse_boolean_frontmatter",
    "parse_frontmatter",
    "parse_skill_frontmatter_fields",
    "parse_skill_paths",
    "parse_slash_command_tools_from_frontmatter",
]
