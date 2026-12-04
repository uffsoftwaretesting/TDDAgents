from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass
from typing import Any

from app.skills.load_skills_dir import (
    SESSION_ID_PLACEHOLDER,
    SKILL_DIR_PLACEHOLDER,
    SkillCommand,
    coerce_description_to_string,
    extract_description_from_markdown,
    parse_boolean_frontmatter,
    parse_frontmatter,
    parse_slash_command_tools_from_frontmatter,
)
from app.types.plugin import LoadedPlugin, get_plugin_error_message
from app.utils.argument_substitution import parse_argument_names, substitute_arguments
from app.utils.model.model import parse_user_specified_model
from app.utils.plugins.plugin_loader import load_all_plugins_cache_only
from app.utils.plugins.plugin_options_storage import (
    load_plugin_options,
    substitute_plugin_variables,
    substitute_user_config_in_content,
)
from app.utils.plugins.walk_plugin_markdown import walk_plugin_markdown
from app.utils.settings.settings import SettingsLocations

logger = logging.getLogger("TDDOrchestrator.Plugins")

_SKILL_FILE = re.compile(r"^skill\.md\Z", re.IGNORECASE)


@dataclass(frozen=True)
class _PluginRef:
    path: str
    source: str | None


@dataclass(frozen=True)
class PluginSkillCommand(SkillCommand):
    plugin_name: str | None = None
    plugin_path: str = ""
    plugin_source: str = ""
    user_config_schema: Mapping[str, Mapping[str, Any]] | None = None
    settings_locations: SettingsLocations | None = None
    is_skill_mode: bool = False
    file_path: str = ""

    def prompt_for_command(self, args: str, session_id: str = "") -> str:
        skill_dir = os.path.dirname(self.file_path)
        content = (
            f"Base directory for this skill: {skill_dir}\n\n{self.markdown_content}"
            if self.is_skill_mode
            else self.markdown_content
        )
        content = substitute_arguments(content, args, True, self.argument_names)
        content = substitute_plugin_variables(content, _PluginRef(self.plugin_path, self.plugin_source))
        if self.user_config_schema and self.settings_locations is not None:
            content = substitute_user_config_in_content(
                content, load_plugin_options(self.plugin_source, self.settings_locations), self.user_config_schema)
        if self.is_skill_mode:
            content = content.replace(SKILL_DIR_PLACEHOLDER, skill_dir)
        return content.replace(SESSION_ID_PLACEHOLDER, session_id)


@dataclass(frozen=True)
class _MarkdownFile:
    file_path: str
    base_dir: str
    frontmatter: dict[str, Any]
    content: str


def is_duplicate_path(file_path: str, loaded_paths: set[str]) -> bool:
    resolved = os.path.realpath(file_path)
    if resolved in loaded_paths:
        return True
    loaded_paths.add(resolved)
    return False


def is_skill_file(file_path: str) -> bool:
    return _SKILL_FILE.search(os.path.basename(file_path)) is not None


def _namespace(directory: str, base_dir: str) -> str:
    relative = directory[len(base_dir):].lstrip("/") if directory.startswith(base_dir) else ""
    return ":".join(relative.split("/")) if relative else ""


def get_command_name_from_file(file_path: str, base_dir: str, plugin_name: str) -> str:
    if is_skill_file(file_path):
        skill_directory = os.path.dirname(file_path)
        namespace = _namespace(os.path.dirname(skill_directory), base_dir)
        base_name = os.path.basename(skill_directory)
    else:
        namespace = _namespace(os.path.dirname(file_path), base_dir)
        base_name = re.sub(r"\.md$", "", os.path.basename(file_path))
    return f"{plugin_name}:{namespace}:{base_name}" if namespace else f"{plugin_name}:{base_name}"


def _read_markdown(file_path: str, base_dir: str) -> _MarkdownFile:
    with open(file_path, encoding="utf-8") as handle:
        frontmatter, content = parse_frontmatter(handle.read())
    return _MarkdownFile(file_path, base_dir, frontmatter, content)


async def _collect_markdown_files(dir_path: str, base_dir: str, loaded_paths: set[str]) -> list[_MarkdownFile]:
    files: list[_MarkdownFile] = []

    async def on_file(full_path: str, _namespace: list[str]) -> None:
        if is_duplicate_path(full_path, loaded_paths):
            return
        files.append(_read_markdown(full_path, base_dir))

    await walk_plugin_markdown(dir_path, on_file, stop_at_skill_dir=True, log_label="commands")
    return files


def transform_plugin_skill_files(files: list[_MarkdownFile]) -> list[_MarkdownFile]:
    by_dir: dict[str, list[_MarkdownFile]] = {}
    for file in files:
        by_dir.setdefault(os.path.dirname(file.file_path), []).append(file)
    result: list[_MarkdownFile] = []
    for directory, dir_files in by_dir.items():
        skill_files = [f for f in dir_files if is_skill_file(f.file_path)]
        if skill_files:
            if len(skill_files) > 1:
                logger.debug("Multiple skill files found in %s, using %s", directory,
                             os.path.basename(skill_files[0].file_path))
            result.append(skill_files[0])
        else:
            result.extend(dir_files)
    return result


def _substitute_allowed_tools(raw: Any, plugin: _PluginRef) -> Any:
    if isinstance(raw, str):
        return substitute_plugin_variables(raw, plugin)
    if isinstance(raw, list):
        return [substitute_plugin_variables(t, plugin) if isinstance(t, str) else t for t in raw]
    return raw


def create_plugin_command(
    command_name: str,
    file: _MarkdownFile,
    plugin: LoadedPlugin,
    locations: SettingsLocations,
    is_skill: bool,
    is_skill_mode: bool = False,
) -> PluginSkillCommand | None:
    try:
        frontmatter, content = file.frontmatter, file.content
        validated = coerce_description_to_string(frontmatter.get("description"), command_name)
        description = validated or extract_description_from_markdown(
            content, "Plugin skill" if is_skill else "Plugin command")
        ref = _PluginRef(plugin.path, plugin.source)
        allowed_tools = parse_slash_command_tools_from_frontmatter(
            _substitute_allowed_tools(frontmatter.get("allowed-tools"), ref))
        model_raw = frontmatter.get("model")
        model = parse_user_specified_model(str(model_raw)) if model_raw and model_raw != "inherit" else None
        user_invocable_raw = frontmatter.get("user-invocable")
        user_invocable = True if user_invocable_raw is None else parse_boolean_frontmatter(user_invocable_raw)
        skill_like = is_skill or is_skill_mode
        argument_hint = frontmatter.get("argument-hint")
        return PluginSkillCommand(
            name=command_name,
            description=description,
            markdown_content=content,
            source="plugin",
            loaded_from="plugin" if skill_like else None,
            skill_root=None,
            display_name=str(frontmatter["name"]) if frontmatter.get("name") else None,
            has_user_specified_description=validated is not None,
            allowed_tools=allowed_tools,
            argument_hint=str(argument_hint) if argument_hint is not None else None,
            argument_names=tuple(parse_argument_names(frontmatter.get("arguments"))),
            when_to_use=frontmatter.get("when_to_use"),
            version=frontmatter.get("version"),
            model=model,
            disable_model_invocation=parse_boolean_frontmatter(frontmatter.get("disable-model-invocation")),
            user_invocable=user_invocable,
            progress_message="loading" if skill_like else "running",
            plugin_name=plugin.manifest.get("name"),
            plugin_path=plugin.path,
            plugin_source=plugin.source,
            user_config_schema=plugin.manifest.get("userConfig"),
            settings_locations=locations,
            is_skill_mode=is_skill_mode,
            file_path=file.file_path,
        )
    except Exception as exc:
        logger.error("Failed to create command from %s: %s", file.file_path, exc)
        return None


async def load_commands_from_directory(
    commands_path: str, plugin: LoadedPlugin, locations: SettingsLocations, loaded_paths: set[str]
) -> list[PluginSkillCommand]:
    files = transform_plugin_skill_files(await _collect_markdown_files(commands_path, commands_path, loaded_paths))
    commands: list[PluginSkillCommand] = []
    for file in files:
        name = get_command_name_from_file(file.file_path, file.base_dir, plugin.name)
        command = create_plugin_command(name, file, plugin, locations, is_skill_file(file.file_path))
        if command is not None:
            commands.append(command)
    return commands


def _apply_metadata(frontmatter: Mapping[str, Any], metadata: Mapping[str, Any]) -> dict[str, Any]:
    final = dict(frontmatter)
    if metadata.get("description"):
        final["description"] = metadata["description"]
    if metadata.get("argumentHint"):
        final["argument-hint"] = metadata["argumentHint"]
    if metadata.get("model"):
        final["model"] = metadata["model"]
    if metadata.get("allowedTools"):
        final["allowed-tools"] = ",".join(metadata["allowedTools"])
    return final


async def _load_command_path(
    command_path: str, plugin: LoadedPlugin, locations: SettingsLocations, loaded_paths: set[str]
) -> list[PluginSkillCommand]:
    try:
        if os.path.isdir(command_path):
            commands = await load_commands_from_directory(command_path, plugin, locations, loaded_paths)
            if not commands:
                logger.warning(
                    "Warning: No commands found in plugin %s custom directory: %s. Expected .md files or SKILL.md "
                    "in subdirectories.", plugin.name, command_path)
            return commands
        if os.path.isfile(command_path) and command_path.endswith(".md"):
            if is_duplicate_path(command_path, loaded_paths):
                return []
            file = _read_markdown(command_path, os.path.dirname(command_path))
            command_name: str | None = None
            metadata: Mapping[str, Any] | None = None
            for name, entry in (plugin.commands_metadata or {}).items():
                source = entry.get("source")
                if source and command_path == os.path.normpath(os.path.join(plugin.path, source)):
                    command_name, metadata = f"{plugin.name}:{name}", entry
                    break
            if command_name is None:
                command_name = f"{plugin.name}:{re.sub(r'\.md$', '', os.path.basename(command_path))}"
            if metadata is not None:
                file = _MarkdownFile(file.file_path, file.base_dir, _apply_metadata(file.frontmatter, metadata),
                                     file.content)
            command = create_plugin_command(command_name, file, plugin, locations, False)
            return [command] if command is not None else []
        return []
    except Exception as exc:
        logger.error("Failed to load commands from plugin %s custom path %s: %s", plugin.name, command_path, exc)
        return []


def _inline_commands(plugin: LoadedPlugin, locations: SettingsLocations) -> list[PluginSkillCommand]:
    commands: list[PluginSkillCommand] = []
    for name, metadata in (plugin.commands_metadata or {}).items():
        if not metadata.get("content") or metadata.get("source"):
            continue
        try:
            frontmatter, content = parse_frontmatter(str(metadata["content"]))
            command_name = f"{plugin.name}:{name}"
            file = _MarkdownFile(f"<inline:{command_name}>", plugin.path, _apply_metadata(frontmatter, metadata),
                                 content)
            command = create_plugin_command(command_name, file, plugin, locations, False)
            if command is not None:
                commands.append(command)
        except Exception as exc:
            logger.error("Failed to load inline content command %s from plugin %s: %s", name, plugin.name, exc)
    return commands


async def _commands_of(plugin: LoadedPlugin, locations: SettingsLocations) -> list[PluginSkillCommand]:
    loaded_paths: set[str] = set()
    commands: list[PluginSkillCommand] = []
    if plugin.commands_path:
        try:
            commands.extend(await load_commands_from_directory(plugin.commands_path, plugin, locations, loaded_paths))
        except Exception as exc:
            logger.error("Failed to load commands from plugin %s default directory: %s", plugin.name, exc)
    for found in await asyncio.gather(*(
            _load_command_path(p, plugin, locations, loaded_paths) for p in plugin.commands_paths or ())):
        commands.extend(found)
    commands.extend(_inline_commands(plugin, locations))
    return commands


async def load_skills_from_directory(
    skills_path: str, plugin: LoadedPlugin, locations: SettingsLocations, loaded_paths: set[str]
) -> list[PluginSkillCommand]:
    direct = os.path.join(skills_path, "SKILL.md")
    if os.path.isfile(direct):
        if is_duplicate_path(direct, loaded_paths):
            return []
        try:
            file = _read_markdown(direct, os.path.dirname(direct))
        except OSError as exc:
            logger.error("Failed to load skill from %s: %s", direct, exc)
            return []
        skill = create_plugin_command(f"{plugin.name}:{os.path.basename(skills_path)}", file, plugin, locations,
                                      True, is_skill_mode=True)
        return [skill] if skill is not None else []
    try:
        entries = sorted(os.scandir(skills_path), key=lambda e: e.name)
    except OSError as exc:
        if not isinstance(exc, FileNotFoundError):
            logger.error("Failed to load skills from directory %s: %s", skills_path, exc)
        return []
    skills: list[PluginSkillCommand] = []
    for entry in entries:
        if not entry.is_dir() and not entry.is_symlink():
            continue
        skill_file = os.path.join(skills_path, entry.name, "SKILL.md")
        try:
            file = _read_markdown(skill_file, os.path.dirname(skill_file))
        except OSError as exc:
            if not isinstance(exc, (FileNotFoundError, NotADirectoryError)):
                logger.error("Failed to load skill from %s: %s", skill_file, exc)
            continue
        if is_duplicate_path(skill_file, loaded_paths):
            continue
        skill = create_plugin_command(f"{plugin.name}:{entry.name}", file, plugin, locations, True,
                                      is_skill_mode=True)
        if skill is not None:
            skills.append(skill)
    return skills


async def _skills_of(plugin: LoadedPlugin, locations: SettingsLocations) -> list[PluginSkillCommand]:
    loaded_paths: set[str] = set()
    skills: list[PluginSkillCommand] = []
    for path in [*([plugin.skills_path] if plugin.skills_path else []), *(plugin.skills_paths or ())]:
        try:
            skills.extend(await load_skills_from_directory(path, plugin, locations, loaded_paths))
        except Exception as exc:
            logger.error("Failed to load skills from plugin %s path %s: %s", plugin.name, path, exc)
    return skills


Loader = Callable[[LoadedPlugin, SettingsLocations], Coroutine[Any, Any, list[PluginSkillCommand]]]


class _Memo:
    def __init__(self, loader: Loader, label: str) -> None:
        self.loader = loader
        self.label = label
        self.cache: dict[SettingsLocations, list[PluginSkillCommand]] = {}

    async def __call__(self, locations: SettingsLocations) -> list[PluginSkillCommand]:
        cached = self.cache.get(locations)
        if cached is not None:
            return list(cached)
        result = await load_all_plugins_cache_only(locations)
        if result.errors:
            logger.debug("Plugin loading errors: %s", ", ".join(get_plugin_error_message(e) for e in result.errors))
        per_plugin = await asyncio.gather(*(self.loader(p, locations) for p in result.enabled))
        loaded = [c for commands in per_plugin for c in commands]
        logger.debug("Total plugin %s loaded: %d", self.label, len(loaded))
        self.cache[locations] = loaded
        return list(loaded)


get_plugin_commands = _Memo(_commands_of, "commands")
get_plugin_skills = _Memo(_skills_of, "skills")


def clear_plugin_command_cache() -> None:
    get_plugin_commands.cache.clear()


def clear_plugin_skills_cache() -> None:
    get_plugin_skills.cache.clear()


async def get_all_plugin_commands(locations: SettingsLocations) -> list[PluginSkillCommand]:
    commands, skills = await asyncio.gather(get_plugin_commands(locations), get_plugin_skills(locations))
    return [*commands, *skills]


__all__ = [
    "PluginSkillCommand",
    "clear_plugin_command_cache",
    "clear_plugin_skills_cache",
    "create_plugin_command",
    "get_all_plugin_commands",
    "get_command_name_from_file",
    "get_plugin_commands",
    "get_plugin_skills",
    "is_duplicate_path",
    "is_skill_file",
    "load_commands_from_directory",
    "load_skills_from_directory",
    "transform_plugin_skill_files",
]
