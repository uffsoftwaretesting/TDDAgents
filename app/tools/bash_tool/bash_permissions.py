from __future__ import annotations

import os
import re
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import replace
from typing import Any, Literal

from app.tools.bash_tool.bash_security import (
    bash_command_is_safe,
    injection_check_disabled,
    strip_safe_heredoc_substitutions,
    try_parse_shell_command,
)
from app.tools.bash_tool.path_validation import (
    MAX_DIRS_TO_LIST,
    format_directory_list,
    validate_path,
    validate_single_path_command,
)
from app.tools.bash_tool.read_only_validation import SANDBOXED_OUTSIDE_ORIGINAL_CWD, is_bash_read_only
from app.tools.bash_tool.sed_validation import check_sed_constraints
from app.types.permissions import (
    PermissionBehavior,
    PermissionMode,
    PermissionResult,
    PermissionRule,
    PermissionRuleSource,
    ToolPermissionContext,
)
from app.utils.bash.commands import (
    OutputRedirection,
    extract_output_redirections,
    get_pipe_segments,
    is_unsafe_compound_command,
    split_command,
    without_output_redirections,
)
from app.utils.permissions.permission_rule_parser import permission_rule_value_to_string
from app.utils.permissions.permission_update import PermissionUpdate
from app.utils.permissions.permissions import create_permission_request_message
from app.utils.permissions.shell_rule_matching import (
    match_wildcard_pattern,
    parse_permission_rule,
    suggestion_for_exact_command,
)

BASH_TOOL_NAME = "Bash"

MAX_SUGGESTED_RULES_FOR_COMPOUND = 5

MatchMode = Literal["exact", "prefix"]

SAFE_ENV_VARS: frozenset[str] = frozenset({
    "GOEXPERIMENT", "GOOS", "GOARCH", "CGO_ENABLED", "GO111MODULE",
    "RUST_BACKTRACE", "RUST_LOG",
    "NODE_ENV",
    "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE",
    "PYTEST_DISABLE_PLUGIN_AUTOLOAD", "PYTEST_DEBUG",
    "ANTHROPIC_API_KEY",
    "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "LC_TIME", "CHARSET",
    "TERM", "COLORTERM", "NO_COLOR", "FORCE_COLOR", "TZ",
    "LS_COLORS", "LSCOLORS", "GREP_COLOR", "GREP_COLORS", "GCC_COLORS",
    "TIME_STYLE", "BLOCK_SIZE", "BLOCKSIZE",
})

ANT_ONLY_SAFE_ENV_VARS: frozenset[str] = frozenset({
    "KUBECONFIG", "DOCKER_HOST", "AWS_PROFILE", "CLOUDSDK_CORE_PROJECT", "CLUSTER",
    "COO_CLUSTER", "COO_CLUSTER_NAME", "COO_NAMESPACE", "COO_LAUNCH_YAML_DRY_RUN",
    "SKIP_NODE_VERSION_CHECK", "EXPECTTEST_ACCEPT", "CI", "GIT_LFS_SKIP_SMUDGE",
    "CUDA_VISIBLE_DEVICES", "JAX_PLATFORMS", "COLUMNS", "TMUX",
    "POSTGRESQL_VERSION", "FIRESTORE_EMULATOR_HOST", "HARNESS_QUIET",
    "TEST_CROSSCHECK_LISTS_MATCH_UPDATE", "DBT_PER_DEVELOPER_ENVIRONMENTS", "STATSIG_FORD_DB_CHECKS",
    "ANT_ENVIRONMENT", "ANT_SERVICE", "MONOREPO_ROOT_DIR", "PYENV_VERSION",
    "PGPASSWORD", "GH_TOKEN", "GROWTHBOOK_API_KEY",
})

ACCEPT_EDITS_ALLOWED_COMMANDS: tuple[str, ...] = ("mkdir", "touch", "rm", "rmdir", "mv", "cp", "sed")

_JS_TRIM_CHARS = (
    "\t\n\x0b\x0c\r              "
    "    　﻿"
)

_SAFE_WRAPPER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"timeout[ \t]+(?:(?:--(?:foreground|preserve-status|verbose)|--(?:kill-after|signal)=[A-Za-z0-9_.+-]+"
        r"|--(?:kill-after|signal)[ \t]+[A-Za-z0-9_.+-]+|-v|-[ks][ \t]+[A-Za-z0-9_.+-]+|-[ks][A-Za-z0-9_.+-]+)"
        r"[ \t]+)*(?:--[ \t]+)?[0-9]+(?:\.[0-9]+)?[smhd]?[ \t]+"
    ),
    re.compile(r"time[ \t]+(?:--[ \t]+)?"),
    re.compile(r"nice(?:[ \t]+-n[ \t]+-?[0-9]+|[ \t]+-[0-9]+)?[ \t]+(?:--[ \t]+)?"),
    re.compile(r"stdbuf(?:[ \t]+-[ioe][LN0-9]+)+[ \t]+(?:--[ \t]+)?"),
    re.compile(r"nohup[ \t]+(?:--[ \t]+)?"),
)
_SAFE_ENV_VAR_PATTERN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=([A-Za-z0-9_./:-]+)[ \t]+")
_JS_ESCAPE = "\\\\[^\n\r\u2028\u2029]"
_ANY_ENV_VAR_PATTERN = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]*\])?)\+?="
    "(?:'[^'\n\r]*'|\"(?:" + _JS_ESCAPE + "|[^\"$`\\\\\n\r])*\"|" + _JS_ESCAPE + "|[^ \t\n\r$`;|&()<>\\\\'\"])*[ \t]+",
)
_WS = "[" + "\t\n\x0b\x0c\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff" + "]"
_PROCESS_SUBSTITUTION = re.compile(">>" + _WS + "*>" + _WS + r"*\(|>" + _WS + "*>" + _WS + r"*\(|<" + _WS + r"*\(")


def _js_trim(s: str) -> str:
    return s.strip(_JS_TRIM_CHARS)


def request_message(tool_name: str = BASH_TOOL_NAME, decision_reason: Mapping[str, Any] | None = None) -> str:
    return create_permission_request_message(tool_name, decision_reason)


def _ask(reason: str, message: str | None = None) -> PermissionResult:
    decision = {"type": "other", "reason": reason}
    return PermissionResult(
        behavior=PermissionBehavior.ASK,
        message=message if message is not None else request_message(BASH_TOOL_NAME, decision),
        decision_reason=decision,
    )


def strip_comment_lines(command: str) -> str:
    lines = [line for line in command.split("\n") if _js_trim(line) != "" and not _js_trim(line).startswith("#")]
    return "\n".join(lines) if lines else command


def strip_safe_wrappers(command: str) -> str:
    stripped = command
    previous = ""
    while stripped != previous:
        previous = stripped
        stripped = strip_comment_lines(stripped)
        m = _SAFE_ENV_VAR_PATTERN.match(stripped)
        if m:
            name = m.group(1)
            ant_only = os.environ.get("USER_TYPE") == "ant" and name in ANT_ONLY_SAFE_ENV_VARS
            if name in SAFE_ENV_VARS or ant_only:
                stripped = stripped[m.end():]

    previous = ""
    while stripped != previous:
        previous = stripped
        stripped = strip_comment_lines(stripped)
        for pattern in _SAFE_WRAPPER_PATTERNS:
            stripped = pattern.sub("", stripped, count=1) if pattern.match(stripped) else stripped
    return _js_trim(stripped)


BINARY_HIJACK_VARS = re.compile(r"^(LD_|DYLD_|PATH$)")


def strip_all_leading_env_vars(command: str, blocklist: re.Pattern[str] | None = None) -> str:
    stripped = command
    previous = ""
    while stripped != previous:
        previous = stripped
        stripped = strip_comment_lines(stripped)
        m = _ANY_ENV_VAR_PATTERN.match(stripped)
        if not m:
            continue
        if blocklist is not None and blocklist.search(m.group(1)):
            break
        stripped = stripped[m.end():]
    return _js_trim(stripped)


def get_rule_by_contents_for_tool(
    context: ToolPermissionContext, tool_name: str, behavior: PermissionBehavior
) -> dict[str, PermissionRule]:
    source = {
        PermissionBehavior.ALLOW: context.always_allow_rules,
        PermissionBehavior.DENY: context.always_deny_rules,
        PermissionBehavior.ASK: context.always_ask_rules,
    }[behavior]
    by_content: dict[str, PermissionRule] = {}
    for rule in source:
        if rule.tool_name == tool_name and rule.rule_content is not None and rule.rule_behavior == behavior:
            by_content[rule.rule_content] = rule
    return by_content


def filter_rules_by_contents_matching_input(
    command: str,
    rules: dict[str, PermissionRule],
    match_mode: MatchMode,
    *,
    strip_all_env_vars: bool = False,
    skip_compound_check: bool = False,
) -> list[PermissionRule]:
    command = _js_trim(command)
    without_redirections = extract_output_redirections(command).command_without_redirections
    for_matching = [command, without_redirections] if match_mode == "exact" else [without_redirections]

    candidates: list[str] = []
    for cmd in for_matching:
        stripped = strip_safe_wrappers(cmd)
        candidates.extend([cmd, stripped] if stripped != cmd else [cmd])

    if strip_all_env_vars:
        seen = set(candidates)
        start = 0
        while start < len(candidates):
            end = len(candidates)
            for idx in range(start, end):
                cmd = candidates[idx]
                if not cmd:
                    continue
                for variant in (strip_all_leading_env_vars(cmd), strip_safe_wrappers(cmd)):
                    if variant not in seen:
                        candidates.append(variant)
                        seen.add(variant)
            start = end

    compound: dict[str, bool] = {}
    if match_mode == "prefix" and not skip_compound_check:
        for cmd in candidates:
            if cmd not in compound:
                compound[cmd] = len(split_command(cmd)) > 1

    def matches(content: str) -> bool:
        rule = parse_permission_rule(content)
        for cmd in candidates:
            if rule.type == "exact":
                if rule.value == cmd:
                    return True
            elif rule.type == "prefix":
                if match_mode == "exact":
                    if rule.value == cmd:
                        return True
                    continue
                if compound.get(cmd):
                    continue
                if cmd == rule.value or cmd.startswith(rule.value + " "):
                    return True
                xargs = "xargs " + rule.value
                if cmd == xargs or cmd.startswith(xargs + " "):
                    return True
            else:
                if match_mode == "exact" or compound.get(cmd):
                    continue
                if match_wildcard_pattern(rule.value, cmd):
                    return True
        return False

    return [rule for content, rule in rules.items() if matches(content)]


def matching_rules_for_input(
    command: str,
    context: ToolPermissionContext,
    match_mode: MatchMode,
    *,
    skip_compound_check: bool = False,
) -> tuple[list[PermissionRule], list[PermissionRule], list[PermissionRule]]:
    deny = filter_rules_by_contents_matching_input(
        command,
        get_rule_by_contents_for_tool(context, BASH_TOOL_NAME, PermissionBehavior.DENY),
        match_mode,
        strip_all_env_vars=True,
        skip_compound_check=True,
    )
    ask = filter_rules_by_contents_matching_input(
        command,
        get_rule_by_contents_for_tool(context, BASH_TOOL_NAME, PermissionBehavior.ASK),
        match_mode,
        strip_all_env_vars=True,
        skip_compound_check=True,
    )
    allow = filter_rules_by_contents_matching_input(
        command,
        get_rule_by_contents_for_tool(context, BASH_TOOL_NAME, PermissionBehavior.ALLOW),
        match_mode,
        skip_compound_check=skip_compound_check,
    )
    return deny, ask, allow


def _deny_for_rule(command: str, rule: PermissionRule) -> PermissionResult:
    return PermissionResult(
        behavior=PermissionBehavior.DENY,
        message=f"Permission to use {BASH_TOOL_NAME} with command {command} has been denied.",
        decision_reason={"type": "rule", "rule": rule},
    )


def _ask_for_rule(rule: PermissionRule) -> PermissionResult:
    return PermissionResult(
        behavior=PermissionBehavior.ASK,
        message=request_message(),
        decision_reason={"type": "rule", "rule": rule},
    )


def _allow_for_rule(input_args: Mapping[str, Any], rule: PermissionRule) -> PermissionResult:
    return PermissionResult(
        behavior=PermissionBehavior.ALLOW,
        updated_input=dict(input_args),
        decision_reason={"type": "rule", "rule": rule},
    )


def _requires_approval(command: str) -> PermissionResult:
    decision = {"type": "other", "reason": "This command requires approval"}
    return PermissionResult(
        behavior=PermissionBehavior.PASSTHROUGH,
        message=request_message(BASH_TOOL_NAME, decision),
        decision_reason=decision,
        suggestions=suggestion_for_exact_command(BASH_TOOL_NAME, command),
    )


def bash_tool_check_exact_match_permission(
    input_args: Mapping[str, Any], context: ToolPermissionContext
) -> PermissionResult:
    command = str(input_args.get("command") or "")
    trimmed = _js_trim(command)
    deny, ask, allow = matching_rules_for_input(command, context, "exact")
    if deny:
        return _deny_for_rule(trimmed, deny[0])
    if ask:
        return _ask_for_rule(ask[0])
    if allow:
        return _allow_for_rule(input_args, allow[0])
    return _requires_approval(command)


def check_permission_mode(command: str, context: ToolPermissionContext) -> PermissionResult:
    if context.mode == PermissionMode.BYPASS_PERMISSIONS:
        return PermissionResult(
            behavior=PermissionBehavior.PASSTHROUGH, message="Bypass mode is handled in main permission flow"
        )
    if context.mode == PermissionMode.DONT_ASK:
        return PermissionResult(
            behavior=PermissionBehavior.PASSTHROUGH, message="DontAsk mode is handled in main permission flow"
        )
    for cmd in split_command(command):
        parts = re.split("[" + _JS_TRIM_CHARS + "]+", _js_trim(cmd))
        base = parts[0] if parts else ""
        if not base:
            continue
        if context.mode == PermissionMode.ACCEPT_EDITS and base in ACCEPT_EDITS_ALLOWED_COMMANDS:
            return PermissionResult(
                behavior=PermissionBehavior.ALLOW,
                updated_input={"command": cmd},
                decision_reason={"type": "mode", "mode": PermissionMode.ACCEPT_EDITS},
            )
    return PermissionResult(behavior=PermissionBehavior.PASSTHROUGH, message="No mode-specific validation required")


def validate_output_redirections(
    redirections: tuple[OutputRedirection, ...],
    cwd: str,
    context: ToolPermissionContext,
    compound_command_has_cd: bool = False,
) -> PermissionResult:
    if compound_command_has_cd and redirections:
        return PermissionResult(
            behavior=PermissionBehavior.ASK,
            message=(
                "Commands that change directories and write via output redirection require explicit approval "
                "to ensure paths are evaluated correctly. For security, TDDAgents cannot automatically "
                "determine the final working directory when 'cd' is used in compound commands."
            ),
            decision_reason={
                "type": "other",
                "reason": "Compound command contains cd with output redirection - manual approval required "
                "to prevent path resolution bypass",
            },
        )
    for redirection in redirections:
        if redirection.target == "/dev/null":
            continue
        allowed, resolved, reason = validate_path(redirection.target, cwd, context, "create")
        if allowed:
            continue
        reason_type = reason.get("type") if reason else None
        if reason_type == "rule":
            return PermissionResult(
                behavior=PermissionBehavior.DENY,
                message=f"Output redirection to '{resolved}' was blocked by a deny rule.",
                decision_reason=reason,
            )
        if reason is not None and reason_type in ("other", "safetyCheck"):
            message = str(reason.get("reason"))
        else:
            dirs = format_directory_list([cwd, *context.additional_working_directories])
            message = (
                f"Output redirection to '{resolved}' was blocked. For security, TDDAgents may only write to "
                f"files in the allowed working directories for this session: {dirs}."
            )
        return PermissionResult(behavior=PermissionBehavior.ASK, message=message, decision_reason=reason)
    return PermissionResult(behavior=PermissionBehavior.PASSTHROUGH, message="No unsafe redirections found")


def check_path_constraints(
    command: str,
    cwd: str,
    context: ToolPermissionContext,
    compound_command_has_cd: bool = False,
) -> PermissionResult:
    if _PROCESS_SUBSTITUTION.search(command):
        return PermissionResult(
            behavior=PermissionBehavior.ASK,
            message=(
                "Process substitution (>(...) or <(...)) can execute arbitrary commands "
                "and requires manual approval"
            ),
            decision_reason={"type": "other", "reason": "Process substitution requires manual approval"},
        )
    extraction = extract_output_redirections(command)
    if extraction.has_dangerous_redirection:
        reason = "Shell expansion syntax in paths requires manual approval"
        return PermissionResult(
            behavior=PermissionBehavior.ASK, message=reason, decision_reason={"type": "other", "reason": reason}
        )
    result = validate_output_redirections(extraction.redirections, cwd, context, compound_command_has_cd)
    if result.behavior != PermissionBehavior.PASSTHROUGH:
        return result
    for cmd in split_command(command):
        result = validate_single_path_command(cmd, cwd, context, compound_command_has_cd)
        if result.behavior in (PermissionBehavior.ASK, PermissionBehavior.DENY):
            return result
    return PermissionResult(behavior=PermissionBehavior.PASSTHROUGH, message="All path commands validated successfully")


def bash_tool_check_permission(
    command: str,
    context: ToolPermissionContext,
    cwd: str,
    compound_command_has_cd: bool = False,
) -> PermissionResult:
    trimmed = _js_trim(command)
    exact = bash_tool_check_exact_match_permission({"command": command}, context)
    if exact.behavior in (PermissionBehavior.DENY, PermissionBehavior.ASK):
        return exact

    deny, ask, allow = matching_rules_for_input(command, context, "prefix")
    if deny:
        return _deny_for_rule(trimmed, deny[0])
    if ask:
        return _ask_for_rule(ask[0])

    path_result = check_path_constraints(command, cwd, context, compound_command_has_cd)
    if path_result.behavior != PermissionBehavior.PASSTHROUGH:
        return path_result

    if exact.behavior == PermissionBehavior.ALLOW:
        return exact
    if allow:
        return _allow_for_rule({"command": command}, allow[0])

    sed_result = check_sed_constraints(command, context)
    if sed_result.behavior != PermissionBehavior.PASSTHROUGH:
        return sed_result

    mode_result = check_permission_mode(command, context)
    if mode_result.behavior != PermissionBehavior.PASSTHROUGH:
        return mode_result

    if is_bash_read_only({"command": command}, cwd):
        return PermissionResult(
            behavior=PermissionBehavior.ALLOW,
            updated_input={"command": command},
            decision_reason={"type": "other", "reason": "Read-only command is allowed"},
        )
    return _requires_approval(command)


def check_command_and_suggest_rules(
    command: str,
    context: ToolPermissionContext,
    cwd: str,
    compound_command_has_cd: bool = False,
) -> PermissionResult:
    exact = bash_tool_check_exact_match_permission({"command": command}, context)
    if exact.behavior != PermissionBehavior.PASSTHROUGH:
        return exact

    result = bash_tool_check_permission(command, context, cwd, compound_command_has_cd)
    if result.behavior in (PermissionBehavior.DENY, PermissionBehavior.ASK):
        return result

    if not injection_check_disabled():
        safety = bash_command_is_safe(command)
        if safety.behavior != PermissionBehavior.PASSTHROUGH:
            reason = (
                safety.message
                if safety.behavior == PermissionBehavior.ASK and safety.message
                else "This command contains patterns that could pose security risks and requires approval"
            )
            return replace(_ask(reason), suggestions=())

    if result.behavior == PermissionBehavior.ALLOW:
        return result
    return replace(result, suggestions=suggestion_for_exact_command(BASH_TOOL_NAME, command))


def is_normalized_git_command(command: str) -> bool:
    if command.startswith("git ") or command == "git":
        return True
    stripped = strip_safe_wrappers(command)
    parsed = try_parse_shell_command(stripped)
    if parsed.success and parsed.tokens:
        first = parsed.tokens[0]
        if first == "git":
            return True
        return first == "xargs" and "git" in parsed.tokens
    return re.match(r"git(?:[" + _JS_TRIM_CHARS + r"]|\Z)", stripped) is not None


def is_normalized_cd_command(command: str) -> bool:
    stripped = strip_safe_wrappers(command)
    parsed = try_parse_shell_command(stripped)
    if parsed.success and parsed.tokens:
        return parsed.tokens[0] in ("cd", "pushd", "popd")
    return re.match(r"(?:cd|pushd|popd)(?:[" + _JS_TRIM_CHARS + r"]|\Z)", stripped) is not None


def command_has_any_cd(command: str) -> bool:
    return any(is_normalized_cd_command(_js_trim(sub)) for sub in split_command(command))


_MULTIPLE_CD_REASON = "Multiple directory changes in one command require approval for clarity"
_CD_GIT_REASON = "Compound commands with cd and git require approval to prevent bare repository attacks"


def _segmented_command_permission_result(
    input_args: Mapping[str, Any], segments: list[str], context: ToolPermissionContext, cwd: str
) -> PermissionResult:
    cd_segments = [s for s in segments if is_normalized_cd_command(_js_trim(s))]
    if len(cd_segments) > 1:
        return _ask(_MULTIPLE_CD_REASON)

    has_cd = False
    has_git = False
    for segment in segments:
        for sub in split_command(segment):
            if is_normalized_cd_command(_js_trim(sub)):
                has_cd = True
            if is_normalized_git_command(_js_trim(sub)):
                has_git = True
    if has_cd and has_git:
        return _ask(_CD_GIT_REASON)

    results: dict[str, PermissionResult] = {}
    for segment in segments:
        trimmed = _js_trim(segment)
        if not trimmed:
            continue
        results[trimmed] = bash_tool_has_permission({**input_args, "command": trimmed}, context, cwd)

    for seg_command, seg_result in results.items():
        if seg_result.behavior == PermissionBehavior.DENY:
            return PermissionResult(
                behavior=PermissionBehavior.DENY,
                message=seg_result.message or f"Permission denied for: {seg_command}",
                decision_reason={"type": "subcommandResults", "reasons": results},
            )
    if all(r.behavior == PermissionBehavior.ALLOW for r in results.values()):
        return PermissionResult(
            behavior=PermissionBehavior.ALLOW,
            updated_input=dict(input_args),
            decision_reason={"type": "subcommandResults", "reasons": results},
        )
    suggestions = tuple(
        update for result in results.values() if result.behavior != PermissionBehavior.ALLOW
        for update in result.suggestions or ()
    )
    decision = {"type": "subcommandResults", "reasons": results}
    return PermissionResult(
        behavior=PermissionBehavior.ASK,
        message=request_message(BASH_TOOL_NAME, decision),
        decision_reason=decision,
        suggestions=suggestions or None,
    )


def check_command_operator_permissions(
    input_args: Mapping[str, Any], context: ToolPermissionContext, cwd: str
) -> PermissionResult:
    command = str(input_args.get("command") or "")
    if is_unsafe_compound_command(command):
        safety = bash_command_is_safe(command)
        reason = (
            safety.message
            if safety.behavior == PermissionBehavior.ASK and safety.message
            else "This command uses shell operators that require approval for safety"
        )
        return _ask(reason)
    segments = get_pipe_segments(command)
    if len(segments) <= 1:
        return PermissionResult(behavior=PermissionBehavior.PASSTHROUGH, message="No pipes found in command")
    stripped_segments = [without_output_redirections(s) for s in segments]
    return _segmented_command_permission_result(input_args, stripped_segments, context, cwd)


AUTO_ALLOWED_WITH_SANDBOX = "Auto-allowed with sandbox (autoAllowBashIfSandboxed enabled)"


_SANDBOX_CHECK: ContextVar[Any] = ContextVar("bash_sandbox_check", default=None)


def check_sandbox_auto_allow(input_args: Mapping[str, Any], context: ToolPermissionContext) -> PermissionResult:
    command = str(input_args.get("command") or "")
    trimmed = _js_trim(command)
    deny, ask, _allow = matching_rules_for_input(command, context, "prefix")
    if deny:
        return _deny_for_rule(trimmed, deny[0])
    subcommands = split_command(trimmed)
    if len(subcommands) > 1:
        first_ask: PermissionRule | None = None
        for sub in subcommands:
            sub_deny, sub_ask, _sub_allow = matching_rules_for_input(sub, context, "prefix")
            if sub_deny:
                return _deny_for_rule(trimmed, sub_deny[0])
            if first_ask is None and sub_ask:
                first_ask = sub_ask[0]
        if first_ask is not None:
            return _ask_for_rule(first_ask)
    if ask:
        return _ask_for_rule(ask[0])
    return PermissionResult(
        behavior=PermissionBehavior.ALLOW,
        updated_input=dict(input_args),
        decision_reason={"type": "other", "reason": AUTO_ALLOWED_WITH_SANDBOX},
    )


def _sandbox_auto_allow(input_args: Mapping[str, Any], context: ToolPermissionContext) -> PermissionResult | None:
    from app.tools.bash_tool.should_use_sandbox import should_use_sandbox

    sandbox = _SANDBOX_CHECK.get()
    if sandbox is None:
        return None
    if not (sandbox.is_sandboxing_enabled() and sandbox.is_auto_allow_bash_if_sandboxed_enabled()
            and should_use_sandbox(dict(input_args), sandbox)):
        return None
    result = check_sandbox_auto_allow(input_args, context)
    return result if result.behavior != PermissionBehavior.PASSTHROUGH else None


def bash_tool_has_permission_in_sandbox(
    input_args: Mapping[str, Any], context: ToolPermissionContext, cwd: str, *, sandbox: Any, original_cwd: str,
) -> PermissionResult:
    gate = sandbox is not None and sandbox.is_sandboxing_enabled() and cwd != original_cwd
    check_token = _SANDBOX_CHECK.set(sandbox)
    gate_token = SANDBOXED_OUTSIDE_ORIGINAL_CWD.set(gate)
    try:
        return bash_tool_has_permission(input_args, context, cwd)
    finally:
        SANDBOXED_OUTSIDE_ORIGINAL_CWD.reset(gate_token)
        _SANDBOX_CHECK.reset(check_token)


def bash_tool_has_permission(
    input_args: Mapping[str, Any], context: ToolPermissionContext, cwd: str
) -> PermissionResult:
    command = str(input_args.get("command") or "")
    parsed = try_parse_shell_command(command)
    if not parsed.success:
        return _ask(f"Command contains malformed syntax that cannot be parsed: {parsed.error}")

    sandbox_result = _sandbox_auto_allow(input_args, context)
    if sandbox_result is not None:
        return sandbox_result

    exact = bash_tool_check_exact_match_permission(input_args, context)
    if exact.behavior == PermissionBehavior.DENY:
        return exact

    operator_result = check_command_operator_permissions(input_args, context, cwd)
    if operator_result.behavior != PermissionBehavior.PASSTHROUGH:
        if operator_result.behavior == PermissionBehavior.ALLOW:
            if not injection_check_disabled():
                safety = bash_command_is_safe(command)
                if safety.behavior not in (PermissionBehavior.PASSTHROUGH, PermissionBehavior.ALLOW):
                    return _ask(safety.message or "Command contains patterns that require approval")
            path_result = check_path_constraints(command, cwd, context, command_has_any_cd(command))
            if path_result.behavior != PermissionBehavior.PASSTHROUGH:
                return path_result
        return operator_result

    if not injection_check_disabled():
        original = bash_command_is_safe(command)
        if original.behavior == PermissionBehavior.ASK and original.is_bash_security_check_for_misparsing:
            remainder = strip_safe_heredoc_substitutions(command)
            remainder_result = bash_command_is_safe(remainder) if remainder is not None else None
            if remainder_result is None or (
                remainder_result.behavior == PermissionBehavior.ASK
                and remainder_result.is_bash_security_check_for_misparsing
            ):
                if exact.behavior == PermissionBehavior.ALLOW:
                    return exact
                return _ask(original.message)

    subcommands = [s for s in split_command(command) if s != f"cd {cwd}"]

    cd_commands = [s for s in subcommands if is_normalized_cd_command(s)]
    if len(cd_commands) > 1:
        return _ask(_MULTIPLE_CD_REASON)
    compound_has_cd = bool(cd_commands)
    if compound_has_cd and any(is_normalized_git_command(_js_trim(s)) for s in subcommands):
        return _ask(_CD_GIT_REASON)

    decisions = [bash_tool_check_permission(s, context, cwd, compound_has_cd) for s in subcommands]
    if any(d.behavior == PermissionBehavior.DENY for d in decisions):
        return PermissionResult(
            behavior=PermissionBehavior.DENY,
            message=f"Permission to use {BASH_TOOL_NAME} with command {command} has been denied.",
            decision_reason={"type": "subcommandResults", "reasons": dict(zip(subcommands, decisions))},
        )

    path_result = check_path_constraints(command, cwd, context, compound_has_cd)
    if path_result.behavior == PermissionBehavior.DENY:
        return path_result

    ask_result = next((d for d in decisions if d.behavior == PermissionBehavior.ASK), None)
    non_allow = sum(1 for d in decisions if d.behavior != PermissionBehavior.ALLOW)
    if path_result.behavior == PermissionBehavior.ASK and ask_result is None:
        return path_result
    if ask_result is not None and non_allow == 1:
        return ask_result

    if exact.behavior == PermissionBehavior.ALLOW:
        return exact

    possible_injection = False
    if not injection_check_disabled():
        possible_injection = any(
            bash_command_is_safe(s).behavior != PermissionBehavior.PASSTHROUGH for s in subcommands
        )
    if all(d.behavior == PermissionBehavior.ALLOW for d in decisions) and not possible_injection:
        return PermissionResult(
            behavior=PermissionBehavior.ALLOW,
            updated_input=dict(input_args),
            decision_reason={"type": "subcommandResults", "reasons": dict(zip(subcommands, decisions))},
        )

    if len(subcommands) == 1:
        return check_command_and_suggest_rules(subcommands[0], context, cwd, compound_has_cd)

    results = {s: check_command_and_suggest_rules(s, context, cwd, compound_has_cd) for s in subcommands}
    if all(r.behavior == PermissionBehavior.ALLOW for r in results.values()):
        return PermissionResult(
            behavior=PermissionBehavior.ALLOW,
            updated_input=dict(input_args),
            decision_reason={"type": "subcommandResults", "reasons": results},
        )
    decision = {"type": "subcommandResults", "reasons": results}
    return PermissionResult(
        behavior=PermissionBehavior.ASK if ask_result is not None else PermissionBehavior.PASSTHROUGH,
        message=request_message(BASH_TOOL_NAME, decision),
        decision_reason=decision,
        suggestions=compound_suggestions(results),
    )


def compound_suggestions(results: Mapping[str, PermissionResult]) -> tuple[Any, ...] | None:
    collected: dict[str, tuple[str, str | None]] = {}
    for subcommand, result in results.items():
        if result.behavior not in (PermissionBehavior.ASK, PermissionBehavior.PASSTHROUGH):
            continue
        rules = [rule for update in result.suggestions or () if update.type == "addRules" for rule in update.rules]
        for rule in rules:
            collected[permission_rule_value_to_string(*rule)] = rule
        reason = result.decision_reason or {}
        if result.behavior == PermissionBehavior.ASK and not rules and reason.get("type") != "rule":
            collected[permission_rule_value_to_string(BASH_TOOL_NAME, subcommand)] = (BASH_TOOL_NAME, subcommand)
    capped = list(collected.values())[:MAX_SUGGESTED_RULES_FOR_COMPOUND]
    if not capped:
        return None
    return (PermissionUpdate("addRules", PermissionRuleSource.LOCAL_SETTINGS, rules=tuple(capped),
                             behavior=PermissionBehavior.ALLOW),)


__all__ = [
    "ACCEPT_EDITS_ALLOWED_COMMANDS",
    "ANT_ONLY_SAFE_ENV_VARS",
    "AUTO_ALLOWED_WITH_SANDBOX",
    "BASH_TOOL_NAME",
    "BINARY_HIJACK_VARS",
    "MAX_DIRS_TO_LIST",
    "SAFE_ENV_VARS",
    "bash_tool_check_exact_match_permission",
    "bash_tool_check_permission",
    "bash_tool_has_permission",
    "bash_tool_has_permission_in_sandbox",
    "check_command_and_suggest_rules",
    "check_command_operator_permissions",
    "check_path_constraints",
    "check_permission_mode",
    "check_sandbox_auto_allow",
    "command_has_any_cd",
    "filter_rules_by_contents_matching_input",
    "format_directory_list",
    "get_rule_by_contents_for_tool",
    "is_normalized_cd_command",
    "is_normalized_git_command",
    "matching_rules_for_input",
    "request_message",
    "strip_all_leading_env_vars",
    "strip_comment_lines",
    "strip_safe_wrappers",
    "validate_output_redirections",
]
