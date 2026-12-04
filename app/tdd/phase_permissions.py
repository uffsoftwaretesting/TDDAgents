from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from app.tdd.ledger import PhaseLedger, TddPhase
from app.tdd.project_config import PROJECT_CONFIG_FILE, TestFileRules, project_relative_path
from app.types.permissions import (
    PermissionBehavior,
    PermissionRule,
    PermissionRuleSource,
)

if TYPE_CHECKING:
    from app.tool import Tool

BACK_TO_RED = (
    "If a test is wrong (it contradicts the specification), go back to RED: spawn the tester agent "
    "(Agent with subagent_type 'tester') to fix it. That restarts this sub-requirement at RED; then "
    "implement again."
)

BASH_TOOL_NAME = "Bash"

IMPLEMENTATION_WRITER_TOOL_NAMES: frozenset[str] = frozenset({
    "WriteImplementation",
    "WriteCode",
    "EditImplementation",
    "EditCode",
})

TEST_WRITER_TOOL_NAMES: frozenset[str] = frozenset({
    "WriteTest",
    "EditTest",
})

GENERIC_WRITER_TOOL_NAMES: frozenset[str] = frozenset({
    "WriteFile",
    "Edit",
    "MultiEdit",
})


def is_implementation_writing_tool(tool: Tool) -> bool:
    if tool.name in IMPLEMENTATION_WRITER_TOOL_NAMES:
        return True
    fn = getattr(tool, "is_implementation_writer", None)
    if callable(fn):
        try:
            return bool(fn())
        except Exception:
            return False
    return False


def is_test_writing_tool(tool: Tool) -> bool:
    if tool.name in TEST_WRITER_TOOL_NAMES:
        return True
    fn = getattr(tool, "is_test_writer", None)
    if callable(fn):
        try:
            return bool(fn())
        except Exception:
            return False
    return False


NO_PROJECT_CONFIG = (
    "the project declares no test command, so its test files cannot be told from its production code. "
    "The project's configuration is declared in the plan's \"## Project Configuration\" section and approved "
    "with the plan (ExitPlanMode)."
)


def classify_path(path: str, rules: TestFileRules, root: str | None) -> str:
    relative = project_relative_path(path, root)
    if relative is None:
        placeable = root is not None or not os.path.isabs(os.path.expanduser(str(path).strip()))
        return "outside" if placeable else "production"
    if rules.is_manifest(relative):
        return "manifest"
    return "test" if rules.is_test_code(relative) else "production"


def get_phase_deny_rules(ledger: PhaseLedger) -> tuple[PermissionRule, ...]:
    if ledger.phase == TddPhase.RED:
        names = IMPLEMENTATION_WRITER_TOOL_NAMES
    elif ledger.phase == TddPhase.GREEN:
        names = TEST_WRITER_TOOL_NAMES
    else:
        return ()
    return tuple(PermissionRule(tool_name=name, rule_behavior=PermissionBehavior.DENY,
                                source=PermissionRuleSource.POLICY_SETTINGS) for name in sorted(names))


def check_tdd_phase_permission(
    tool: Tool,
    input_args: dict[str, Any],
    ledger: PhaseLedger,
    *,
    rules: TestFileRules | None,
    root: str | None = None,
    agent_memory: bool = False,
    plan_file: bool = False,
    cwd_offset: str | None = None,
) -> tuple[bool, str]:
    if tool.name == "RunTests" or ((agent_memory or plan_file) and tool.name in GENERIC_WRITER_TOOL_NAMES):
        return True, ""

    if tool.name == BASH_TOOL_NAME:
        from app.tdd.bash_phase_permissions import check_bash_tdd_phase

        return check_bash_tdd_phase(str(input_args.get("command") or ""), ledger, cwd_offset, rules=rules, root=root)

    raw_path = input_args.get("path") or input_args.get("file_path")
    if raw_path and tool.name in GENERIC_WRITER_TOOL_NAMES \
            and project_relative_path(str(raw_path), root) == PROJECT_CONFIG_FILE:
        return True, ""
    if rules is None:
        if (raw_path and tool.name in GENERIC_WRITER_TOOL_NAMES) or is_implementation_writing_tool(tool) \
                or is_test_writing_tool(tool):
            return False, f"TDD phase {ledger.phase} denies '{tool.name}': {NO_PROJECT_CONFIG}"
        return True, ""
    kind = classify_path(str(raw_path), rules, root) if raw_path else None
    if kind == "manifest" and tool.name in GENERIC_WRITER_TOOL_NAMES:
        return True, ""

    if ledger.phase == TddPhase.RED:
        if is_implementation_writing_tool(tool):
            return (
                False,
                (f"TDD phase RED denies implementation-writing tool '{tool.name}': "
                 "write and run this sub-requirement's tests first."),
            )
        if tool.name in GENERIC_WRITER_TOOL_NAMES and raw_path:
            path = str(raw_path)
            if kind == "production":
                return (
                    False,
                    (f"TDD phase RED denies writing to production file '{path}'. "
                     "Only test files may be written in RED phase."),
                )
    elif ledger.phase == TddPhase.GREEN:
        if is_test_writing_tool(tool):
            return (
                False,
                f"TDD phase {ledger.phase} denies test-writing tool '{tool.name}'.",
            )
        if tool.name in GENERIC_WRITER_TOOL_NAMES and raw_path:
            path = str(raw_path)
            if kind == "test":
                return (
                    False,
                    (f"TDD phase {ledger.phase} denies modifying test file '{path}': GREEN implements "
                     f"what the tests describe. Tests can be improved in REFACTOR. {BACK_TO_RED}"),
                )

    return True, ""
