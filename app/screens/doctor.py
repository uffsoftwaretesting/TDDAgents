from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.components.design_system.dialog import CANCELLED, DialogIO
from app.components.mcp.mcp_parsing_warnings import mcp_parsing_warnings
from app.components.sandbox.sandbox_doctor_section import sandbox_doctor_section
from app.components.validation_errors_list import render_validation_errors
from app.tool import Tool
from app.types.permissions import ToolPermissionContext
from app.types.plugin import PluginError, get_plugin_error_message
from app.utils.analyze_context import TokenCounter, rough_count_tokens
from app.utils.tddagentsmd import MemoryFileInfo
from app.utils.doctor_context_warnings import ContextWarning, ContextWarnings, check_context_warnings
from app.utils.doctor_diagnostic import DiagnosticInfo, get_doctor_diagnostic
from app.utils.env_validation import validate_bounded_int_env_var
from app.utils.settings.all_errors import get_settings_with_all_errors, is_mcp_error
from app.utils.settings.settings import SettingsLocations
from app.utils.settings.validation import ValidationError
from app.utils.shell.output_limits import BASH_MAX_OUTPUT_DEFAULT, BASH_MAX_OUTPUT_UPPER_LIMIT
from app.utils.task.disk_output import TASK_MAX_OUTPUT_DEFAULT, TASK_MAX_OUTPUT_UPPER_LIMIT
from app.utils.tokens import get_model_max_output_tokens

WARNING = "⚠"
PRESS_ENTER_TO_CONTINUE = "Press Enter to continue…"
DISMISSED = "TDDAgents diagnostics dismissed"
MAX_OUTPUT_TOKENS_REFERENCE_MODEL = "claude-opus-4-6"
MAX_OUTPUT_TOKENS_ENV = "TDDAGENTS_MAX_OUTPUT_TOKENS"


@dataclass(frozen=True, slots=True)
class DoctorContext:
    locations: SettingsLocations | None
    workspace: Any = None
    tools: Sequence[Tool] = ()
    active_agents: Iterable[Any] | None = None
    permission_context: ToolPermissionContext = field(default_factory=ToolPermissionContext)
    plugin_errors: Sequence[PluginError] = ()
    count_tokens: TokenCounter = rough_count_tokens
    memory_files: Callable[[], Sequence[MemoryFileInfo]] = tuple
    failed_agent_files: Callable[[], Sequence[tuple[str, str]]] = tuple
    environ: Any = field(default_factory=lambda: os.environ)
    sandbox: Any = None


def environment_variable_errors(environ: Any) -> list[tuple[str, str, str]]:
    max_tokens_default, max_tokens_upper = get_model_max_output_tokens(MAX_OUTPUT_TOKENS_REFERENCE_MODEL)
    checks = (
        ("BASH_MAX_OUTPUT_LENGTH", BASH_MAX_OUTPUT_DEFAULT, BASH_MAX_OUTPUT_UPPER_LIMIT),
        ("TASK_MAX_OUTPUT_LENGTH", TASK_MAX_OUTPUT_DEFAULT, TASK_MAX_OUTPUT_UPPER_LIMIT),
        (MAX_OUTPUT_TOKENS_ENV, max_tokens_default, max_tokens_upper),
    )
    errors: list[tuple[str, str, str]] = []
    for name, default, upper in checks:
        result = validate_bounded_int_env_var(name, environ.get(name), default, upper)
        if result.status != "valid":
            errors.append((name, result.status, result.message or ""))
    return errors


def diagnostics_section(diagnostic: DiagnosticInfo, settings_errors: Sequence[ValidationError]) -> list[str]:
    rg = diagnostic.ripgrep_status
    mode = "vendor" if rg.mode == "builtin" else (rg.system_path or "system")
    lines = [
        "Diagnostics",
        f"└ Currently running: {diagnostic.installation_type} ({diagnostic.version})",
        f"└ Path: {diagnostic.installation_path}",
        f"└ Invoked: {diagnostic.invoked_binary}",
        f"└ Search: {'OK' if rg.working else 'Not working'} ({mode})",
    ]
    if diagnostic.warnings:
        lines.append("")
        for warning in diagnostic.warnings:
            lines += [f"Warning: {warning.issue}", f"Fix: {warning.fix}"]
    if settings_errors:
        lines += ["", "Invalid Settings", *render_validation_errors(settings_errors), ""]
    return lines


def environment_variables_section(errors: Sequence[tuple[str, str, str]]) -> list[str]:
    if not errors:
        return []
    return ["Environment Variables", *(f"└ {name}: {message}" for name, _status, message in errors)]


def agent_parse_errors_section(failed: Sequence[tuple[str, str]]) -> list[str]:
    if not failed:
        return []
    return ["Agent Parse Errors", f"└ Failed to parse {len(failed)} agent file(s):",
            *(f"  └ {path}: {error}" for path, error in failed)]


def plugin_errors_section(errors: Sequence[PluginError]) -> list[str]:
    if not errors:
        return []
    lines = ["Plugin Errors", f"└ {len(errors)} plugin error(s) detected:"]
    for error in errors:
        entry: dict[str, Any] = dict(error)
        plugin = f" [{entry['plugin']}]" if entry.get("plugin") else ""
        lines.append(f"  └ {entry.get('source') or 'unknown'}{plugin}: {get_plugin_error_message(error)}")
    return lines


def unreachable_rules_section(warning: ContextWarning | None) -> list[str]:
    if warning is None:
        return []
    return ["Unreachable Permission Rules", f"└ {WARNING} {warning.message}",
            *(f"  └ {detail}" for detail in warning.details)]


def context_usage_section(warnings: ContextWarnings) -> list[str]:
    parts = ((warnings.claude_md_warning, "Files:"), (warnings.agent_warning, "Top contributors:"),
             (warnings.mcp_warning, "MCP servers:"))
    if not any(warning is not None for warning, _ in parts):
        return []
    lines = ["Context Usage Warnings"]
    for warning, heading in parts:
        if warning is not None:
            lines += [f"└ {WARNING} {warning.message}", f"  └ {heading}",
                      *(f"    └ {detail}" for detail in warning.details)]
    return lines


async def doctor_lines(context: DoctorContext) -> list[str]:
    all_errors = get_settings_with_all_errors(context.locations) if context.locations is not None else []
    settings_errors = [error for error in all_errors if not is_mcp_error(error)]
    diagnostic = get_doctor_diagnostic(context.locations, context.workspace)
    warnings = await check_context_warnings(context.tools, context.active_agents, context.permission_context,
                                            context.memory_files(), context.count_tokens)
    sandbox = context.sandbox
    if sandbox is None and context.locations is not None:
        from app.utils.sandbox.sandbox_adapter import SandboxAdapter

        sandbox = SandboxAdapter(context.locations)
    return [
        *diagnostics_section(diagnostic, settings_errors),
        *sandbox_doctor_section(sandbox),
        *(mcp_parsing_warnings(context.locations) if context.locations is not None else []),
        *environment_variables_section(environment_variable_errors(context.environ)),
        *agent_parse_errors_section(context.failed_agent_files()),
        *plugin_errors_section(context.plugin_errors),
        *unreachable_rules_section(warnings.unreachable_rules_warning),
        *context_usage_section(warnings),
    ]


async def doctor(io: DialogIO, context: DoctorContext,
                 lines: Callable[[DoctorContext], Awaitable[list[str]]] = doctor_lines) -> str:
    io.write("Checking installation status…")
    screen = await lines(context)
    await io.ask("\n".join([*screen, "", PRESS_ENTER_TO_CONTINUE]), lambda _line: True, PRESS_ENTER_TO_CONTINUE,
                 CANCELLED)
    return DISMISSED


__all__ = [
    "DISMISSED",
    "MAX_OUTPUT_TOKENS_ENV",
    "MAX_OUTPUT_TOKENS_REFERENCE_MODEL",
    "PRESS_ENTER_TO_CONTINUE",
    "WARNING",
    "DoctorContext",
    "agent_parse_errors_section",
    "context_usage_section",
    "diagnostics_section",
    "doctor",
    "doctor_lines",
    "environment_variable_errors",
    "environment_variables_section",
    "plugin_errors_section",
    "unreachable_rules_section",
]
