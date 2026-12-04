from __future__ import annotations

import logging
from dataclasses import replace

from app.types.permissions import (
    PermissionBehavior,
    PermissionRule,
    PermissionRuleSource,
    ToolPermissionContext,
)
from app.utils.permissions.permission_rule_parser import permission_rule_value_to_string

logger = logging.getLogger("TDDOrchestrator.Permissions")

BASH_TOOL_NAME = "Bash"
AGENT_TOOL_NAME = "Agent"

CROSS_PLATFORM_CODE_EXEC: tuple[str, ...] = (
    "python",
    "python3",
    "python2",
    "node",
    "deno",
    "tsx",
    "ruby",
    "perl",
    "php",
    "lua",
    "npx",
    "bunx",
    "npm run",
    "yarn run",
    "pnpm run",
    "bun run",
    "bash",
    "sh",
    "ssh",
)

DANGEROUS_BASH_PATTERNS: tuple[str, ...] = (
    *CROSS_PLATFORM_CODE_EXEC,
    "zsh",
    "fish",
    "eval",
    "exec",
    "env",
    "xargs",
    "sudo",
)

PERMISSION_UPDATE_DESTINATIONS: frozenset[PermissionRuleSource] = frozenset({
    PermissionRuleSource.USER_SETTINGS,
    PermissionRuleSource.PROJECT_SETTINGS,
    PermissionRuleSource.LOCAL_SETTINGS,
    PermissionRuleSource.SESSION,
    PermissionRuleSource.CLI_ARG,
})


def is_dangerous_bash_permission(tool_name: str, rule_content: str | None) -> bool:
    if tool_name != BASH_TOOL_NAME:
        return False
    if rule_content is None or rule_content == "":
        return True
    content = rule_content.strip().lower()
    if content == "*":
        return True
    for pattern in DANGEROUS_BASH_PATTERNS:
        lower = pattern.lower()
        if content in (lower, f"{lower}:*", f"{lower}*", f"{lower} *"):
            return True
        if content.startswith(f"{lower} -") and content.endswith("*"):
            return True
    return False


def is_dangerous_task_permission(tool_name: str, rule_content: str | None) -> bool:
    from app.utils.settings.settings import normalize_legacy_tool_name

    return normalize_legacy_tool_name(tool_name) == AGENT_TOOL_NAME


def is_dangerous_classifier_permission(tool_name: str, rule_content: str | None) -> bool:
    return is_dangerous_bash_permission(tool_name, rule_content) or is_dangerous_task_permission(
        tool_name, rule_content
    )


def find_dangerous_classifier_permissions(rules: tuple[PermissionRule, ...]) -> tuple[PermissionRule, ...]:
    return tuple(
        rule
        for rule in rules
        if rule.rule_behavior == PermissionBehavior.ALLOW
        and is_dangerous_classifier_permission(rule.tool_name, rule.rule_content)
    )


def strip_dangerous_permissions(context: ToolPermissionContext) -> ToolPermissionContext:
    dangerous = find_dangerous_classifier_permissions(context.always_allow_rules)
    removable = tuple(rule for rule in dangerous if rule.source in PERMISSION_UPDATE_DESTINATIONS)
    for rule in dangerous:
        logger.info(
            "Ignoring dangerous permission %s from %s (bypasses the TDD phase gate)",
            permission_rule_value_to_string(rule.tool_name, rule.rule_content) if rule.rule_content
            else f"{rule.tool_name}(*)",
            rule.source,
        )
    return replace(
        context,
        always_allow_rules=tuple(rule for rule in context.always_allow_rules if rule not in removable),
        stripped_dangerous_rules=context.stripped_dangerous_rules
        + tuple(rule for rule in removable if rule not in context.stripped_dangerous_rules),
    )


__all__ = [
    "CROSS_PLATFORM_CODE_EXEC",
    "DANGEROUS_BASH_PATTERNS",
    "PERMISSION_UPDATE_DESTINATIONS",
    "find_dangerous_classifier_permissions",
    "is_dangerous_bash_permission",
    "is_dangerous_classifier_permission",
    "is_dangerous_task_permission",
    "strip_dangerous_permissions",
]
