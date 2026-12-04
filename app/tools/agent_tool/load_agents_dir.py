from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.memdir.paths import is_auto_memory_enabled
from app.skills.load_skills_dir import parse_slash_command_tools_from_frontmatter
from app.tdd.ledger import TddPhase
from app.types.permissions import PERMISSION_MODES
from app.utils.frontmatter_parser import strip_html_comments
from app.utils.settings.settings import parse_tool_list_from_cli


def _critical_system_reminder(fm: Mapping[str, Any], source: str) -> str | None:
    raw = fm.get("criticalSystemReminder")
    return raw if source == "built-in" and isinstance(raw, str) and raw.strip() else None


class AgentFrontmatterError(ValueError):
    ...


@dataclass(frozen=True, slots=True)
class AgentDefinition:
    name: str
    description: str
    prompt: str
    phase: TddPhase | None = None
    tools: tuple[str, ...] | None = None
    disallowed_tools: tuple[str, ...] | None = None
    permission_mode: str | None = None
    memory: str | None = None
    max_turns: int | None = None
    hooks: dict[str, Any] | None = None
    model: str | None = None
    background: bool | None = None
    skills: tuple[str, ...] = ()
    omit_claude_md: bool = False
    critical_system_reminder: str | None = None
    fork_from: str | None = None
    revert_on_red: bool | None = None
    source: str = "built-in"
    plugin: str | None = None
    base_dir: str = ""
    raw_frontmatter: dict[str, Any] = field(default_factory=dict)


logger = logging.getLogger(__name__)

_VAR_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}|\$\{([A-Za-z0-9_]+)\}|\{([A-Za-z0-9_]+)\}")

_LEADING_INT_RE = re.compile(r"^\s*[+-]?\d+")

_VALID_PERMISSION_MODES: tuple[str, ...] = tuple(str(mode) for mode in PERMISSION_MODES)
BUBBLE_MODE = "bubble"

_VALID_MEMORIES = frozenset({"user", "project", "local", "run", "session", "none"})

_MEMORY_FILE_TOOLS = ("WriteFile", "Edit", "ReadFile")


def render_prompt(
    template: str,
    vars: Mapping[str, Any] | None = None,
    strip_comments: bool = True,
) -> str:
    text = template
    if strip_comments:
        text = strip_html_comments(text)

    if not vars:
        return text

    def _replace(match: Any) -> str:
        key = match.group(1) or match.group(2) or match.group(3)
        if key in vars:
            return str(vars[key])
        return str(match.group(0))

    return str(_VAR_RE.sub(_replace, text))


def parse_markdown_frontmatter(content: str) -> tuple[dict[str, Any], str]:
    stripped = content.lstrip()
    if stripped.startswith("---"):
        parts = stripped.split("---", 2)
        if len(parts) >= 3:
            try:
                data = yaml.safe_load(parts[1])
                fm = data if isinstance(data, dict) else {}
            except yaml.YAMLError as e:
                logger.warning("Failed to parse YAML frontmatter: %s", e)
                fm = {}
            return fm, parts[2].strip()
    return {}, content.strip()


def _parse_positive_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        parsed: int | None = value
    elif isinstance(value, float):
        parsed = int(value) if value.is_integer() else None
    else:
        match = _LEADING_INT_RE.match(str(value))
        parsed = int(match.group(0)) if match else None
    return parsed if parsed is not None and parsed > 0 else None


def _parse_tool_list(value: Any) -> list[str] | None:
    if value is None:
        return None
    if not value:
        return []
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = [item for item in value if isinstance(item, str)]
    else:
        items = []
    if not items:
        return []
    return parse_tool_list_from_cli(items)


def parse_agent_tools_from_frontmatter(value: Any) -> tuple[str, ...] | None:
    parsed = _parse_tool_list(value)
    if parsed is None:
        return None
    if "*" in parsed:
        return None
    return tuple(parsed)


def parse_agent_phase(raw_phase: Any, name: str) -> TddPhase | None:
    if raw_phase is None:
        return None
    norm_phase = str(raw_phase).strip().upper()
    if norm_phase == "POST_GREEN":
        norm_phase = "REFACTOR"
    try:
        return TddPhase(norm_phase)
    except ValueError:
        allowed = [p.value for p in TddPhase] + ["post_green"]
        raise AgentFrontmatterError(
            f"Invalid phase '{raw_phase}' in agent '{name}'. Allowed phases: {allowed}"
        ) from None


def load_agent_definition(
    content: str,
    vars: Mapping[str, Any] | None = None,
    source: str = "built-in",
    base_dir: str = "",
) -> AgentDefinition | None:
    fm, raw_body = parse_markdown_frontmatter(content)
    name = fm.get("name")
    if not name or not isinstance(name, str):
        return None
    description = fm.get("description")
    if not description or not isinstance(description, str):
        logger.debug("Agent file %s is missing required 'description' in frontmatter", base_dir or name)
        return None
    description = description.replace("\\n", "\n")

    phase = parse_agent_phase(fm.get("phase"), name)

    model: str | None = None
    raw_model = fm.get("model")
    if isinstance(raw_model, str) and raw_model.strip():
        trimmed = raw_model.strip()
        model = "inherit" if trimmed.lower() == "inherit" else trimmed

    raw_background = fm.get("background")
    if raw_background not in (None, "true", "false", True, False):
        logger.debug(
            "Agent %s has invalid background value '%s'. Must be 'true', 'false', or omitted.", name, raw_background
        )
    background = True if raw_background in ("true", True) else None

    memory: str | None = None
    raw_memory = fm.get("memory")
    if raw_memory is not None:
        if raw_memory in _VALID_MEMORIES:
            memory = raw_memory
        else:
            logger.debug("Agent %s has invalid memory value '%s'.", name, raw_memory)

    permission_mode: str | None = None
    raw_mode = fm.get("permissionMode")
    if raw_mode:
        if raw_mode in _VALID_PERMISSION_MODES or (raw_mode == BUBBLE_MODE and source == "built-in"):
            permission_mode = raw_mode
        else:
            logger.debug(
                "Agent %s has invalid permissionMode '%s'. Valid options: %s",
                name, raw_mode, ", ".join(_VALID_PERMISSION_MODES),
            )

    raw_max_turns = fm.get("maxTurns")
    max_turns = _parse_positive_int(raw_max_turns)
    if raw_max_turns is not None and max_turns is None:
        logger.debug("Agent %s has invalid maxTurns '%s'. Must be a positive integer.", name, raw_max_turns)

    tools = parse_agent_tools_from_frontmatter(fm.get("tools"))
    if is_auto_memory_enabled() and memory and tools is not None:
        for tool in _MEMORY_FILE_TOOLS:
            if tool not in tools:
                tools = (*tools, tool)

    disallowed_tools = (
        parse_agent_tools_from_frontmatter(fm["disallowedTools"]) if "disallowedTools" in fm else None
    )

    hooks: dict[str, Any] | None = None
    raw_hooks = fm.get("hooks")
    if raw_hooks is not None:
        if isinstance(raw_hooks, dict):
            hooks = raw_hooks
        else:
            logger.debug("Agent %s has invalid hooks: %r", name, raw_hooks)

    return AgentDefinition(
        name=name,
        description=description,
        prompt=render_prompt(raw_body, vars, strip_comments=True),
        phase=phase,
        tools=tools,
        disallowed_tools=disallowed_tools,
        permission_mode=permission_mode,
        memory=memory,
        max_turns=max_turns,
        hooks=hooks,
        model=model,
        background=background,
        skills=parse_slash_command_tools_from_frontmatter(fm.get("skills")),
        omit_claude_md=source == "built-in" and fm.get("omitClaudeMd") is True,
        critical_system_reminder=_critical_system_reminder(fm, source),
        source=source,
        base_dir=base_dir,
        raw_frontmatter=dict(fm),
    )


def load_agent_definition_from_path(
    path: Path | str,
    vars: Mapping[str, Any] | None = None,
    source: str = "built-in",
) -> AgentDefinition | None:
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Agent definition file not found: {file_path}")
    content = file_path.read_text(encoding="utf-8")
    return load_agent_definition(content, vars, source=source, base_dir=str(file_path.parent))


def _load_if_agent(path: Path, source: str, vars: Mapping[str, Any] | None) -> AgentDefinition | None:
    try:
        return load_agent_definition_from_path(path, vars=vars, source=source)
    except AgentFrontmatterError:
        raise
    except Exception as e:
        logger.warning("Failed loading agent from %s: %s", path, e)
        return None


def _agent_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    files: list[Path] = []
    for entry in sorted(directory.iterdir()):
        if entry.is_dir():
            candidate = entry / "AGENT.md"
            if candidate.is_file():
                files.append(candidate)
        elif entry.is_file() and entry.suffix == ".md" and entry.name != "README.md":
            files.append(entry)
    return files


def _scan_agent_dir(
    directory: Path,
    source: str,
    vars: Mapping[str, Any] | None = None,
) -> dict[str, AgentDefinition]:
    agents: dict[str, AgentDefinition] = {}
    for candidate in _agent_files(directory):
        agent_def = _load_if_agent(candidate, source, vars)
        if agent_def is not None:
            agents[agent_def.name] = agent_def
    return agents


def get_parse_error(frontmatter: Mapping[str, Any]) -> str:
    agent_type = frontmatter.get("name")
    if not agent_type or not isinstance(agent_type, str):
        return 'Missing required "name" field in frontmatter'
    description = frontmatter.get("description")
    if not description or not isinstance(description, str):
        return 'Missing required "description" field in frontmatter'
    return "Unknown parsing error"


def get_failed_agent_files(
    project_dir: Path | str,
    user_home: Path | str | None = None,
    vars: Mapping[str, Any] | None = None,
) -> list[tuple[str, str]]:
    home = Path(user_home) if user_home is not None else Path.home()
    failed: list[tuple[str, str]] = []
    for directory in (home / ".tddagents" / "agents", Path(project_dir) / ".tddagents" / "agents"):
        for path in _agent_files(directory):
            try:
                content = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            try:
                agent = load_agent_definition(content, vars, base_dir=str(path.parent))
            except AgentFrontmatterError as error:
                failed.append((str(path), str(error)))
                continue
            except Exception:
                agent = None
            if agent is not None:
                continue
            frontmatter = parse_markdown_frontmatter(content)[0]
            if frontmatter.get("name"):
                failed.append((str(path), get_parse_error(frontmatter)))
    return failed


AGENT_JSON_KEYS: tuple[str, ...] = (
    "tools", "disallowedTools", "model", "effort", "permissionMode", "mcpServers", "hooks", "maxTurns", "skills",
    "initialPrompt", "memory", "background", "isolation",
)


def parse_agent_from_json(
    name: str, definition: Any, source: str = "flagSettings"
) -> AgentDefinition | None:
    import yaml

    if not isinstance(definition, Mapping):
        logger.warning("Agent %s: expected an object", name)
        return None
    description, prompt = definition.get("description"), definition.get("prompt")
    if not isinstance(description, str) or not description:
        logger.warning("Agent %s: Description cannot be empty", name)
        return None
    if not isinstance(prompt, str) or not prompt:
        logger.warning("Agent %s: Prompt cannot be empty", name)
        return None
    frontmatter: dict[str, Any] = {"name": name, "description": description}
    frontmatter.update({key: definition[key] for key in AGENT_JSON_KEYS if key in definition})
    content = f"---\n{yaml.safe_dump(frontmatter, sort_keys=False)}---\n{prompt}"
    try:
        return load_agent_definition(content, source=source)
    except (AgentFrontmatterError, ValueError) as error:
        logger.warning("Error parsing agent %s from JSON: %s", name, error)
        return None


def parse_agents_from_json(agents_json: Any, source: str = "flagSettings") -> dict[str, AgentDefinition]:
    if not isinstance(agents_json, Mapping):
        logger.warning("Error parsing agents from JSON: expected an object")
        return {}
    agents = (parse_agent_from_json(str(name), definition, source) for name, definition in agents_json.items())
    return {agent.name: agent for agent in agents if agent is not None}


BUILT_IN_AGENTS_DIR = Path(__file__).resolve().parents[2] / "prompts" / "agents"


VERIFICATION_AGENT_ENV = "TDDAGENTS_VERIFICATION_AGENT"
VERIFICATION_AGENT_TYPE = "verification"
_FALSY = ("0", "false", "no", "off")


def is_verification_agent_enabled() -> bool:
    return os.environ.get(VERIFICATION_AGENT_ENV, "").strip().lower() not in _FALSY


def get_agent_definitions_with_overrides(
    project_dir: Path | str | None = None,
    user_home: Path | str | None = None,
    built_in_dir: Path | str | None = None,
    vars: Mapping[str, Any] | None = None,
    plugin_agents: Iterable[AgentDefinition] = (),
) -> dict[str, AgentDefinition]:
    definitions: dict[str, AgentDefinition] = {}
    definitions.update(_scan_agent_dir(Path(built_in_dir or BUILT_IN_AGENTS_DIR), "built-in", vars))
    if not is_verification_agent_enabled():
        definitions.pop(VERIFICATION_AGENT_TYPE, None)
    definitions.update({agent.name: agent for agent in plugin_agents})
    home = Path(user_home) if user_home is not None else Path.home()
    definitions.update(_scan_agent_dir(home / ".tddagents" / "agents", "user", vars))
    project = Path(project_dir) if project_dir is not None else Path.cwd()
    definitions.update(_scan_agent_dir(project / ".tddagents" / "agents", "project", vars))
    return definitions
