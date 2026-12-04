from __future__ import annotations

import copy
import json
import logging
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.types.permissions import (
    PERMISSION_MODES,
    PermissionBehavior,
    PermissionMode,
    PermissionRule,
    PermissionRuleSource,
    ToolPermissionContext,
)
from app.utils.debug import TERMINAL, log_for_debugging
from app.utils.permissions.permission_rule_parser import escape_rule_content
from app.utils.settings.settings_cache import get_plugin_settings_base
from app.utils.settings.validation import ValidationError

logger = logging.getLogger("TDDOrchestrator.Permissions")

SETTINGS_DIR = ".tddagents"
SETTINGS_FILENAME = "settings.json"
LOCAL_SETTINGS_FILENAME = "settings.local.json"
MANAGED_DIR = "/etc/tddagents"
MANAGED_SETTINGS_FILENAME = "managed-settings.json"
MANAGED_DROP_IN_DIRNAME = "managed-settings.d"

SUPPORTED_RULE_BEHAVIORS: tuple[PermissionBehavior, ...] = (
    PermissionBehavior.ALLOW,
    PermissionBehavior.DENY,
    PermissionBehavior.ASK,
)

SETTING_SOURCES: tuple[PermissionRuleSource, ...] = (
    PermissionRuleSource.USER_SETTINGS,
    PermissionRuleSource.PROJECT_SETTINGS,
    PermissionRuleSource.LOCAL_SETTINGS,
    PermissionRuleSource.FLAG_SETTINGS,
    PermissionRuleSource.POLICY_SETTINGS,
)

SETTINGS_SOURCES: tuple[PermissionRuleSource, ...] = SETTING_SOURCES[:3]

LEGACY_TOOL_NAME_ALIASES: dict[str, str] = {
    "Task": "Agent",
    "KillShell": "TaskStop",
    "AgentOutputTool": "TaskOutput",
    "BashOutputTool": "TaskOutput",
}


@dataclass(frozen=True, slots=True)
class SettingsLocations:
    project_root: Path
    home: Path | None = None
    flag_settings_path: Path | None = None
    managed_dir: Path = Path(MANAGED_DIR)
    additional_directories: tuple[str, ...] = ()

    @property
    def user_config_dir(self) -> Path:
        base = self.home if self.home is not None else Path.home()
        return base / SETTINGS_DIR


def normalize_legacy_tool_name(name: str) -> str:
    return LEGACY_TOOL_NAME_ALIASES.get(name, name)


def unescape_rule_content(content: str) -> str:
    return content.replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\")


def _escaped(s: str, i: int) -> bool:
    backslashes = 0
    j = i - 1
    while j >= 0 and s[j] == "\\":
        backslashes += 1
        j -= 1
    return backslashes % 2 == 1


def _find_first_unescaped(s: str, char: str) -> int:
    for i, ch in enumerate(s):
        if ch == char and not _escaped(s, i):
            return i
    return -1


def _find_last_unescaped(s: str, char: str) -> int:
    for i in range(len(s) - 1, -1, -1):
        if s[i] == char and not _escaped(s, i):
            return i
    return -1


def permission_rule_value_from_string(rule_string: str) -> tuple[str, str | None]:
    open_idx = _find_first_unescaped(rule_string, "(")
    if open_idx == -1:
        return normalize_legacy_tool_name(rule_string), None
    close_idx = _find_last_unescaped(rule_string, ")")
    if close_idx == -1 or close_idx <= open_idx:
        return normalize_legacy_tool_name(rule_string), None
    if close_idx != len(rule_string) - 1:
        return normalize_legacy_tool_name(rule_string), None
    tool_name = rule_string[:open_idx]
    raw_content = rule_string[open_idx + 1:close_idx]
    if not tool_name:
        return normalize_legacy_tool_name(rule_string), None
    if raw_content in ("", "*"):
        return normalize_legacy_tool_name(tool_name), None
    return normalize_legacy_tool_name(tool_name), unescape_rule_content(raw_content)


def settings_json_to_rules(data: Any, source: PermissionRuleSource, origin: str = "") -> list[PermissionRule]:
    if not isinstance(data, dict):
        return []
    permissions = data.get("permissions")
    if not isinstance(permissions, dict):
        return []
    rules: list[PermissionRule] = []
    for behavior in SUPPORTED_RULE_BEHAVIORS:
        entries = permissions.get(behavior.value)
        if entries is None:
            continue
        if not isinstance(entries, list):
            logger.warning("Ignoring non-list permissions.%s in %s.", behavior.value, origin)
            continue
        for entry in entries:
            if not isinstance(entry, str):
                logger.warning("Ignoring non-string permissions.%s entry in %s.", behavior.value, origin)
                continue
            tool_name, content = permission_rule_value_from_string(entry)
            rules.append(
                PermissionRule(tool_name=tool_name, rule_behavior=behavior, rule_content=content, source=source)
            )
    return rules


def settings_paths(project_root: Path, home: Path | None = None) -> list[Path]:
    locations = SettingsLocations(project_root=Path(project_root), home=home)
    return [
        locations.user_config_dir / SETTINGS_FILENAME,
        locations.project_root / SETTINGS_DIR / SETTINGS_FILENAME,
        locations.project_root / SETTINGS_DIR / LOCAL_SETTINGS_FILENAME,
    ]


def settings_file_path_for_source(source: PermissionRuleSource, locations: SettingsLocations) -> Path | None:
    if source == PermissionRuleSource.USER_SETTINGS:
        return locations.user_config_dir / SETTINGS_FILENAME
    if source == PermissionRuleSource.PROJECT_SETTINGS:
        return locations.project_root / SETTINGS_DIR / SETTINGS_FILENAME
    if source == PermissionRuleSource.LOCAL_SETTINGS:
        return locations.project_root / SETTINGS_DIR / LOCAL_SETTINGS_FILENAME
    if source == PermissionRuleSource.POLICY_SETTINGS:
        return locations.managed_dir / MANAGED_SETTINGS_FILENAME
    if source == PermissionRuleSource.FLAG_SETTINGS:
        return locations.flag_settings_path
    return None


def settings_root_path_for_source(source: PermissionRuleSource, locations: SettingsLocations) -> Path | None:
    if source == PermissionRuleSource.USER_SETTINGS:
        return locations.user_config_dir
    if source == PermissionRuleSource.FLAG_SETTINGS and locations.flag_settings_path is not None:
        return locations.flag_settings_path.resolve().parent
    return None


UTF8_BOM = "\ufeff"


def parse_settings_file_with_errors(path: Path) -> tuple[dict[str, Any] | None, list[ValidationError]]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = None
    except OSError:
        return None, []
    if text is not None:
        text = text.removeprefix(UTF8_BOM)
    if text is not None and text.strip() == "":
        return {}, []
    data: Any = None
    if text is not None:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
    return parse_settings_document(data, str(path))


def parse_settings_file(path: Path) -> dict[str, Any] | None:
    return parse_settings_file_with_errors(path)[0]


def parse_settings_document(data: Any, origin: str) -> tuple[dict[str, Any] | None, list[ValidationError]]:
    from app.utils.settings.schema_validator import safe_parse_settings
    from app.utils.settings.validation import filter_invalid_permission_rules, format_zod_error

    document = copy.deepcopy(data)
    rule_warnings = filter_invalid_permission_rules(document, origin)
    parsed, issues = safe_parse_settings(document)
    if parsed is None:
        errors = format_zod_error(issues, origin)
        log_for_debugging("Invalid settings at {}, file ignored:\n{}".format(
            origin, "\n".join(f"{e.path}: {e.message}" if e.path else e.message for e in errors)))
        return None, [*rule_warnings, *errors]
    return parsed, rule_warnings


def get_inline_flag_settings() -> dict[str, Any] | None:
    from app.bootstrap.state import get_flag_settings_inline
    from app.utils.settings.schema_validator import safe_parse_settings

    inline = get_flag_settings_inline()
    if not inline:
        return None
    return safe_parse_settings(inline)[0]


def merge_settings(target: Mapping[str, Any], source: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(target)
    for key, value in source.items():
        existing = merged.get(key)
        if isinstance(existing, list) and isinstance(value, list):
            combined: list[Any] = []
            for item in [*existing, *value]:
                if item not in combined:
                    combined.append(item)
            merged[key] = combined
        elif isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = merge_settings(existing, value)
        else:
            merged[key] = value
    return merged


def load_managed_file_settings(managed_dir: Path) -> dict[str, Any] | None:
    return load_managed_file_settings_with_errors(managed_dir)[0]


def load_managed_file_settings_with_errors(managed_dir: Path) -> tuple[dict[str, Any] | None, list[ValidationError]]:
    merged: dict[str, Any] = {}
    errors: list[ValidationError] = []
    found = False
    base, base_errors = parse_settings_file_with_errors(managed_dir / MANAGED_SETTINGS_FILENAME)
    errors.extend(base_errors)
    if base:
        merged = merge_settings(merged, base)
        found = True
    drop_in_dir = managed_dir / MANAGED_DROP_IN_DIRNAME
    try:
        names = sorted(
            entry.name
            for entry in drop_in_dir.iterdir()
            if entry.name.endswith(".json") and not entry.name.startswith(".") and entry.is_file()
        )
    except OSError:
        names = []
    for name in names:
        settings, file_errors = parse_settings_file_with_errors(drop_in_dir / name)
        errors.extend(file_errors)
        if settings:
            merged = merge_settings(merged, settings)
            found = True
    return (merged if found else None), errors


def get_settings_for_source(source: PermissionRuleSource, locations: SettingsLocations) -> dict[str, Any] | None:
    if source == PermissionRuleSource.POLICY_SETTINGS:
        return load_managed_file_settings(locations.managed_dir)
    path = settings_file_path_for_source(source, locations)
    file_settings = parse_settings_file(path) if path is not None else None
    if source == PermissionRuleSource.FLAG_SETTINGS:
        inline = get_inline_flag_settings()
        if inline is not None:
            return merge_settings(file_settings or {}, inline)
    return file_settings


def load_settings(locations: SettingsLocations) -> dict[str, Any]:
    return load_settings_with_errors(locations)[0]


def load_settings_with_errors(locations: SettingsLocations) -> tuple[dict[str, Any], list[ValidationError]]:
    merged: dict[str, Any] = {}
    plugin_settings = get_plugin_settings_base()
    if plugin_settings:
        merged = merge_settings(merged, plugin_settings)
    errors: list[ValidationError] = []
    seen_errors: set[tuple[str | None, str, str]] = set()

    def add(file_errors: list[ValidationError]) -> None:
        for error in file_errors:
            key = (error.file, error.path, error.message)
            if key not in seen_errors:
                seen_errors.add(key)
                errors.append(error)

    seen: set[Path] = set()
    for source in SETTING_SOURCES:
        if source == PermissionRuleSource.POLICY_SETTINGS:
            settings, policy_errors = load_managed_file_settings_with_errors(locations.managed_dir)
            if settings:
                merged = merge_settings(merged, settings)
            add(policy_errors)
            continue
        path = settings_file_path_for_source(source, locations)
        if path is not None:
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                settings, file_errors = parse_settings_file_with_errors(path)
                add(file_errors)
                if settings:
                    merged = merge_settings(merged, settings)
        if source == PermissionRuleSource.FLAG_SETTINGS:
            inline = get_inline_flag_settings()
            if inline:
                merged = merge_settings(merged, inline)
    return merged, errors


def get_settings_with_errors(locations: SettingsLocations) -> tuple[dict[str, Any], list[ValidationError]]:
    return load_settings_with_errors(locations)


def get_initial_settings(locations: SettingsLocations) -> dict[str, Any]:
    return load_settings(locations)


SKIP_DANGEROUS_MODE_PROMPT_SOURCES: tuple[PermissionRuleSource, ...] = (
    PermissionRuleSource.USER_SETTINGS,
    PermissionRuleSource.LOCAL_SETTINGS,
    PermissionRuleSource.FLAG_SETTINGS,
    PermissionRuleSource.POLICY_SETTINGS,
)


def has_skip_dangerous_mode_permission_prompt(locations: SettingsLocations) -> bool:
    return any((get_settings_for_source(source, locations) or {}).get("skipDangerousModePermissionPrompt")
               for source in SKIP_DANGEROUS_MODE_PROMPT_SOURCES)


def should_allow_managed_permission_rules_only(locations: SettingsLocations) -> bool:
    policy = get_settings_for_source(PermissionRuleSource.POLICY_SETTINGS, locations) or {}
    return policy.get("allowManagedPermissionRulesOnly") is True


def get_permission_rules_for_source(source: PermissionRuleSource, locations: SettingsLocations) -> list[PermissionRule]:
    origin = settings_file_path_for_source(source, locations)
    return settings_json_to_rules(get_settings_for_source(source, locations), source, str(origin))


def load_all_permission_rules_from_disk(locations: SettingsLocations) -> list[PermissionRule]:
    if should_allow_managed_permission_rules_only(locations):
        return get_permission_rules_for_source(PermissionRuleSource.POLICY_SETTINGS, locations)
    rules: list[PermissionRule] = []
    for source in SETTING_SOURCES:
        rules.extend(get_permission_rules_for_source(source, locations))
    return rules


def load_permission_rules(project_root: Path | str, home: Path | None = None) -> list[PermissionRule]:
    locations = SettingsLocations(project_root=Path(project_root), home=home, managed_dir=Path(os.devnull))
    rules: list[PermissionRule] = []
    for source in SETTINGS_SOURCES:
        rules.extend(get_permission_rules_for_source(source, locations))
    return rules


def parse_tool_list_from_cli(tools: Iterable[str]) -> list[str]:
    result: list[str] = []
    for tool_string in tools:
        if not tool_string:
            continue
        current = ""
        in_parens = False
        for char in tool_string:
            if char == "(":
                in_parens = True
                current += char
            elif char == ")":
                in_parens = False
                current += char
            elif char in (",", " ") and not in_parens:
                if current.strip():
                    result.append(current.strip())
                current = ""
            else:
                current += char
        if current.strip():
            result.append(current.strip())
    return result


def permission_mode_from_string(value: str) -> PermissionMode:
    return PermissionMode(value) if value in PERMISSION_MODES else PermissionMode.DEFAULT


def is_bypass_permissions_mode_disabled(settings: Mapping[str, Any]) -> bool:
    permissions = settings.get("permissions")
    return isinstance(permissions, dict) and permissions.get("disableBypassPermissionsMode") == "disable"


def initial_permission_mode_from_cli(
    *,
    permission_mode_cli: str | None,
    dangerously_skip_permissions: bool,
    settings: Mapping[str, Any],
) -> tuple[PermissionMode, str | None]:
    disabled = is_bypass_permissions_mode_disabled(settings)
    ordered: list[PermissionMode] = []
    if dangerously_skip_permissions:
        ordered.append(PermissionMode.BYPASS_PERMISSIONS)
    if permission_mode_cli:
        ordered.append(permission_mode_from_string(permission_mode_cli))
    permissions = settings.get("permissions")
    default_mode = permissions.get("defaultMode") if isinstance(permissions, dict) else None
    if isinstance(default_mode, str) and default_mode:
        ordered.append(permission_mode_from_string(default_mode))
    notification: str | None = None
    for mode in ordered:
        if mode == PermissionMode.BYPASS_PERMISSIONS and disabled:
            logger.warning("bypassPermissions mode is disabled by settings")
            notification = "Bypass permissions mode was disabled by settings"
            continue
        return mode, notification
    return PermissionMode.DEFAULT, notification


def validate_additional_directory(directory: str, working_dir: Path | None) -> tuple[str | None, str | None]:
    absolute = Path(os.path.expanduser(directory))
    if not absolute.is_absolute() and working_dir is not None:
        absolute = working_dir / absolute
    absolute = Path(os.path.normpath(absolute))
    if not absolute.exists():
        return None, None
    if not absolute.is_dir():
        return None, f"{directory} is not a directory."
    if working_dir is not None:
        resolved_work = working_dir.resolve()
        resolved = absolute.resolve()
        if resolved == resolved_work or resolved_work in resolved.parents:
            return None, None
    return str(absolute), None


def initialize_tool_permission_context(
    locations: SettingsLocations,
    *,
    permission_mode: PermissionMode,
    allow_dangerously_skip_permissions: bool = False,
    allowed_tools_cli: Sequence[str] = (),
    disallowed_tools_cli: Sequence[str] = (),
    add_dirs: Sequence[str] = (),
    working_dir: Path | None = None,
    should_avoid_permission_prompts: bool = True,
) -> tuple[ToolPermissionContext, list[str]]:
    settings = load_settings(locations)
    is_bypass_available = (
        permission_mode == PermissionMode.BYPASS_PERMISSIONS or allow_dangerously_skip_permissions
    ) and not is_bypass_permissions_mode_disabled(settings)

    cli_rules: list[PermissionRule] = []
    for spec in parse_tool_list_from_cli(allowed_tools_cli):
        name, content = permission_rule_value_from_string(spec)
        cli_rules.append(PermissionRule(name, PermissionBehavior.ALLOW, content, PermissionRuleSource.CLI_ARG))
    for spec in parse_tool_list_from_cli(disallowed_tools_cli):
        name, content = permission_rule_value_from_string(spec)
        cli_rules.append(PermissionRule(name, PermissionBehavior.DENY, content, PermissionRuleSource.CLI_ARG))
    rules = [*load_all_permission_rules_from_disk(locations), *cli_rules]

    warnings: list[str] = []
    directories: list[str] = []
    permissions = settings.get("permissions")
    configured = permissions.get("additionalDirectories") if isinstance(permissions, dict) else None
    candidates = [d for d in (configured if isinstance(configured, list) else []) if isinstance(d, str)]
    for directory in [*candidates, *add_dirs]:
        added, warning = validate_additional_directory(directory, working_dir)
        if added is not None and added not in directories:
            directories.append(added)
        if warning is not None:
            warnings.append(warning)

    roots: dict[PermissionRuleSource, str] = {}
    for source in SETTING_SOURCES:
        root = settings_root_path_for_source(source, locations)
        if root is not None:
            roots[source] = str(root)

    context = ToolPermissionContext(
        mode=permission_mode,
        always_allow_rules=tuple(r for r in rules if r.rule_behavior == PermissionBehavior.ALLOW),
        always_deny_rules=tuple(r for r in rules if r.rule_behavior == PermissionBehavior.DENY),
        always_ask_rules=tuple(r for r in rules if r.rule_behavior == PermissionBehavior.ASK),
        is_bypass_permissions_mode_available=is_bypass_available,
        additional_working_directories=tuple(directories),
        should_avoid_permission_prompts=should_avoid_permission_prompts,
        settings_roots=roots,
        settings_locations=locations,
    )
    return context, warnings


def build_tool_permission_context(
    project_root: Path | str,
    home: Path | None = None,
    *,
    flag_settings_path: Path | str | None = None,
    managed_dir: Path | str = MANAGED_DIR,
    permission_mode_cli: str | None = None,
    dangerously_skip_permissions: bool = False,
    allowed_tools_cli: Sequence[str] = (),
    disallowed_tools_cli: Sequence[str] = (),
    add_dirs: Sequence[str] = (),
    working_dir: Path | str | None = None,
    should_avoid_permission_prompts: bool = True,
) -> ToolPermissionContext:
    from app.utils.permissions.dangerous_patterns import strip_dangerous_permissions

    locations = SettingsLocations(
        project_root=Path(project_root),
        home=home,
        flag_settings_path=Path(flag_settings_path) if flag_settings_path is not None else None,
        managed_dir=Path(managed_dir),
    )
    mode, notification = initial_permission_mode_from_cli(
        permission_mode_cli=permission_mode_cli,
        dangerously_skip_permissions=dangerously_skip_permissions,
        settings=load_settings(locations),
    )
    if notification:
        logger.warning(notification, extra=TERMINAL)
    context, warnings = initialize_tool_permission_context(
        locations,
        permission_mode=mode,
        allow_dangerously_skip_permissions=dangerously_skip_permissions,
        allowed_tools_cli=allowed_tools_cli,
        disallowed_tools_cli=disallowed_tools_cli,
        add_dirs=add_dirs,
        working_dir=Path(working_dir) if working_dir is not None else None,
        should_avoid_permission_prompts=should_avoid_permission_prompts,
    )
    for warning in warnings:
        logger.warning(warning, extra=TERMINAL)
    return strip_dangerous_permissions(context)


__all__ = [
    "LEGACY_TOOL_NAME_ALIASES",
    "LOCAL_SETTINGS_FILENAME",
    "MANAGED_DIR",
    "MANAGED_DROP_IN_DIRNAME",
    "MANAGED_SETTINGS_FILENAME",
    "SETTINGS_DIR",
    "SETTINGS_FILENAME",
    "SETTINGS_SOURCES",
    "SETTING_SOURCES",
    "SKIP_DANGEROUS_MODE_PROMPT_SOURCES",
    "SUPPORTED_RULE_BEHAVIORS",
    "SettingsLocations",
    "build_tool_permission_context",
    "escape_rule_content",
    "get_initial_settings",
    "get_inline_flag_settings",
    "get_permission_rules_for_source",
    "get_settings_for_source",
    "get_settings_with_errors",
    "has_skip_dangerous_mode_permission_prompt",
    "initial_permission_mode_from_cli",
    "initialize_tool_permission_context",
    "is_bypass_permissions_mode_disabled",
    "load_all_permission_rules_from_disk",
    "load_managed_file_settings",
    "load_managed_file_settings_with_errors",
    "load_permission_rules",
    "load_settings",
    "load_settings_with_errors",
    "merge_settings",
    "normalize_legacy_tool_name",
    "parse_settings_document",
    "parse_settings_file",
    "parse_settings_file_with_errors",
    "parse_tool_list_from_cli",
    "permission_mode_from_string",
    "permission_rule_value_from_string",
    "settings_file_path_for_source",
    "settings_json_to_rules",
    "settings_paths",
    "settings_root_path_for_source",
    "should_allow_managed_permission_rules_only",
    "unescape_rule_content",
    "validate_additional_directory",
]
