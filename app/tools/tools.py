from __future__ import annotations

from collections.abc import Sequence

from app.tdd.ledger import PhaseLedger, TddPhase
from app.tdd.phase_permissions import (
    get_phase_deny_rules,
    is_implementation_writing_tool,
    is_test_writing_tool,
)
from app.tool import Tool
from app.types.permissions import PermissionRule, ToolPermissionContext
from app.utils.permissions.permissions import get_deny_rule_for_tool

MCP_TOOL_PREFIX = "mcp__"


def is_tool_denied(tool: Tool, deny_rules: set[str]) -> bool:
    if tool.name in deny_rules:
        return True

    for rule in deny_rules:
        if rule.startswith(MCP_TOOL_PREFIX) and tool.name.startswith(rule):
            return True

    return False


def filter_tools_by_deny_rules(
    tools: Sequence[Tool], permission_context: ToolPermissionContext
) -> list[Tool]:
    return [tool for tool in tools if get_deny_rule_for_tool(permission_context, tool.name) is None]


def assemble_tool_pool(
    built_in_tools: Sequence[Tool] = (),
    mcp_tools: Sequence[Tool] = (),
    *,
    deny_rules: Sequence[str | PermissionRule] | set[str] = (),
    phase_ledger: PhaseLedger | None = None,
    permission_context: ToolPermissionContext | None = None,
) -> tuple[Tool, ...]:
    if permission_context is not None:
        built_in_tools = filter_tools_by_deny_rules(built_in_tools, permission_context)
        mcp_tools = filter_tools_by_deny_rules(mcp_tools, permission_context)
    deny_set: set[str] = set()
    for rule in deny_rules:
        if isinstance(rule, PermissionRule):
            if rule.rule_content is None:
                deny_set.add(rule.tool_name)
        else:
            deny_set.add(rule)

    if phase_ledger is not None:
        for phase_rule in get_phase_deny_rules(phase_ledger):
            if phase_rule.rule_content is None:
                deny_set.add(phase_rule.tool_name)

    all_candidates = list(built_in_tools) + list(mcp_tools)

    built_ins: list[Tool] = []
    mcps: list[Tool] = []

    for tool in all_candidates:
        if not tool.is_enabled():
            continue

        if tool.name != "RunTests":
            if is_tool_denied(tool, deny_set):
                continue

            if phase_ledger is not None:
                if phase_ledger.phase == TddPhase.RED and is_implementation_writing_tool(tool):
                    continue
                if phase_ledger.phase == TddPhase.GREEN and is_test_writing_tool(tool):
                    continue
        else:
            user_denies = {
                r.tool_name if isinstance(r, PermissionRule) else r
                for r in deny_rules
                if not isinstance(r, PermissionRule) or r.rule_content is None
            }
            if tool.name in user_denies:
                continue

        if getattr(tool, "is_mcp", False):
            mcps.append(tool)
        else:
            built_ins.append(tool)

    sorted_built_ins = sorted(built_ins, key=lambda t: t.name)
    sorted_mcps = sorted(mcps, key=lambda t: t.name)

    concatenated = sorted_built_ins + sorted_mcps

    seen_names: set[str] = set()
    deduped: list[Tool] = []
    for tool in concatenated:
        if tool.name not in seen_names:
            seen_names.add(tool.name)
            deduped.append(tool)

    return tuple(deduped)
