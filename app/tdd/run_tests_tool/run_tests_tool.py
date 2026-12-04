from __future__ import annotations

import asyncio
import inspect
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from app.tdd.collection_gate import Collection, observe_collection, resolve_ran
from app.tdd.coverage_gate import (
    UNAVAILABLE,
    CoverageReading,
    CoverageStatus,
    production_filter,
    read_coverage,
)
from app.tdd.junit_report import JUnitReport, junit_report_problem, parse_junit_report
from app.tdd.ledger import PhaseLedger, TddPhase, TestFloor, TestRunRecord
from app.tdd.project_config import (
    COVERAGE_REPORT_ENV,
    JUNIT_REPORT_ENV,
    ProjectConfig,
    invalid_project_config_note,
)
from app.tdd.run_judgement import NOT_RUN, UNDECLARED, Judgement, Outcome, judge
from app.tdd.run_tests_tool import ui
from app.tdd.suite_fingerprint import (
    file_changed,
    fingerprint_test_files,
    hash_test_files,
    have_tests_changed,
    project_files,
)
from app.tdd.test_listing import TestListing, run_test_listing
from app.tool import BuiltTool, ToolContext, ToolResult, build_tool
from app.utils.frontmatter_parser import parse_markdown_frontmatter
from app.workspace.base import WorkspaceCancelled

PROMPT_PATH = Path(__file__).with_name("prompt.md")

NO_TEST_COMMAND = "the project declares no test command (its configuration is approved with the plan)"


@dataclass(frozen=True, slots=True)
class SuiteExecutionResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    coverage: CoverageReading = UNAVAILABLE
    report: JUnitReport | None = None
    report_problem: str | None = None
    command: str = ""
    listing: TestListing | None = None
    __test__: bool = False


TestRunner = Callable[[ToolContext], Awaitable[SuiteExecutionResult] | SuiteExecutionResult]


class RunTestsUnavailable(Exception):
    ...


def run_tests_timeout_seconds() -> float:
    from app.tools.bash_tool.bash_tool import get_default_bash_timeout_ms

    return get_default_bash_timeout_ms() / 1000


def _host_path(ws: Any, path: str) -> str:
    root = getattr(ws, "root", None)
    return str(Path(root) / path) if root is not None else path


def _discard(ws: Any, path: str) -> None:
    try:
        ws.write_file(path, "")
        ws.delete_file(path)
    except Exception:
        pass


def _read_and_discard(ws: Any, path: str) -> str | None:
    try:
        text: str | None = str(ws.read_file(path))
    except Exception:
        text = None
    _discard(ws, path)
    return text


def report_environment(ws: Any, config: ProjectConfig) -> dict[str, str]:
    env = {JUNIT_REPORT_ENV: _host_path(ws, config.junit_report_path)}
    if config.coverage_report is not None:
        env[COVERAGE_REPORT_ENV] = _host_path(ws, config.coverage_report.report_path)
    return env


INTERRUPTED_RUN = "the test run was interrupted"


def run_suite(ws: Any, config: ProjectConfig, *, timeout: float | None = None,
              env: Mapping[str, str] | None = None, sandbox: bool = False, cancel: Any = None) -> SuiteExecutionResult:
    if ws is None or not hasattr(ws, "execute"):
        raise RunTestsUnavailable("no workspace is available to run the tests in")
    coverage_path = config.coverage_report.report_path if config.coverage_report is not None else None
    for path in (config.junit_report_path, coverage_path):
        if path is not None:
            _discard(ws, path)
    environment = {**(env or {}), **report_environment(ws, config)}
    limit = timeout if timeout is not None else run_tests_timeout_seconds()
    extra: dict[str, Any] = {"cancel": cancel} if cancel is not None else {}
    try:
        res = ws.execute(config.test, timeout=limit, env=environment, sandbox=sandbox, **extra)
    except WorkspaceCancelled as exc:
        raise RunTestsUnavailable(INTERRUPTED_RUN) from exc
    except Exception as exc:
        raise RunTestsUnavailable(f"the test command could not be executed in the workspace: {exc}") from exc
    root = getattr(ws, "root", None)
    report_text = _read_and_discard(ws, config.junit_report_path)
    report = parse_junit_report(report_text, root)
    report_problem = junit_report_problem(report_text) if report is None else None
    coverage = UNAVAILABLE
    if config.coverage_report is not None and coverage_path is not None:
        rules = config.rules
        include = production_filter(lambda path: rules.is_test_code(path) or rules.is_excluded(path), root)
        coverage = read_coverage(_read_and_discard(ws, coverage_path), config.coverage_report.format, include)
    listing = None
    if config.list_tests is not None and report is not None and report.tests and _names_no_files(ws, config, report):
        listing = run_test_listing(ws, config, timeout=limit, env=environment, sandbox=sandbox)
    return SuiteExecutionResult(exit_code=res.exit_code, stdout=res.stdout, stderr=res.stderr, coverage=coverage,
                                report=report, report_problem=report_problem, command=config.test, listing=listing)


def _names_no_files(ws: Any, config: ProjectConfig, report: JUnitReport) -> bool:
    files = project_files(ws, config.rules)
    return resolve_ran(report, frozenset(files) if files is not None else None, config.rules) is None


async def _default_test_runner(context: ToolContext) -> SuiteExecutionResult:
    custom_runner: Any = getattr(context, "test_runner", None)
    if callable(custom_runner):
        res = custom_runner(context)
        out = await res if inspect.isawaitable(res) else res
        if isinstance(out, SuiteExecutionResult):
            return out
        exit_code = getattr(out, "exit_code", None)
        if not isinstance(exit_code, int):
            raise RunTestsUnavailable("the attached test runner returned no exit code")
        return SuiteExecutionResult(exit_code=exit_code)
    config = context.get_app_state().project_config
    if config is None:
        raise RunTestsUnavailable(NO_TEST_COMMAND)
    return await asyncio.to_thread(run_suite, getattr(context, "workspace", None), config,
                                   sandbox=sandbox_for_tests(context), cancel=getattr(context, "cancel", None))


def sandbox_for_tests(context: Any) -> bool:
    sandbox = getattr(context, "sandbox_manager", None)
    return sandbox is not None and bool(sandbox.is_sandboxing_enabled())


PHASE_RULES: dict[TddPhase, str] = {
    TddPhase.RED: ("RED ends with a completed run of the test command (its tests pass or fail), in which no "
                   "declared test file is named as not run and no file the declaration does not cover ran, after "
                   "the sub-requirement's test files changed"),
    TddPhase.GREEN: ("GREEN ends with a run that exits 0, whose JUnit report records tests, none failed, errored "
                     "or skipped, and in which every declared test file is named as run (by the JUnit report, else "
                     "by the listTests command) and no file the declaration does not cover ran"),
    TddPhase.REFACTOR: ("REFACTOR ends with a run that exits 0, whose JUnit report records tests, none failed, "
                        "errored or skipped, and in which every declared test file is named as run (by the JUnit "
                        "report, else by the listTests command) and no file the declaration does not cover ran"),
}

NOT_EVIDENCE = ("TDD ledger: unchanged. A run is evidence only when the test command completes: it fails, or it "
                "exits 0 with a JUnit report that records tests; this one did not.")

BACKGROUND_LEDGER = "TDD ledger: not changed by a background agent's run."

NO_OUTPUT = "(RunTests completed with no output)"


def coverage_line(coverage: CoverageReading) -> str:
    if coverage.status == CoverageStatus.MEASURED:
        return f"Coverage: {coverage.percent:.1f}% (line + branch)"
    if coverage.status == CoverageStatus.NO_CODE:
        return "Coverage: no production code to measure"
    return "Coverage: not measured"


def report_line(report: JUnitReport | None, problem: str | None = None) -> str:
    if report is None:
        if problem is not None:
            return f"JUnit report: written, but not readable as a JUnit report ({problem})"
        return "JUnit report: none was written"
    return (f"JUnit report: {report.tests} test(s), {report.failures} failed, {report.errors} errored, "
            f"{report.skipped} skipped")


def failed_case_lines(report: JUnitReport | None) -> list[str]:
    if report is None:
        return []
    lines = []
    for case in report.failed_cases:
        kind = "Failed test" if case.outcome == "failure" else "Errored test"
        line = f"{kind}: {case.label}"
        if case.file and case.file not in case.label:
            line += f" ({case.file})"
        if case.message:
            line += f": {case.message}"
        lines.append(line)
    return lines


def collection_lines(collection: Collection | None) -> list[str]:
    if collection is None:
        return []
    lines = []
    listing = collection.listing
    if listing is not None:
        line = f"listTests: {listing.command}"
        if listing.fact is not None:
            line += f" ({listing.fact})"
        lines.append(line)
    if collection.uncollected:
        lines.append(f"Declared test files the run did not run: {', '.join(collection.uncollected)}")
    if collection.undeclared:
        lines.append(f"Files the run ran that the declaration does not cover: {', '.join(collection.undeclared)}")
    if collection.unknown:
        lines.append(f"Declared test files the run did not run: unknown ({'; '.join(collection.unknown)})")
    return lines


def observation_lines(result: SuiteExecutionResult, judgement: Judgement,
                      collection: Collection | None = None) -> list[str]:
    lines = [f"Exit code {result.exit_code} ({judgement.meaning})"]
    if result.command:
        lines.insert(0, f"Command: {result.command}")
    lines.append(report_line(result.report, result.report_problem))
    lines.extend(failed_case_lines(result.report))
    lines.extend(collection_lines(collection))
    lines.append(coverage_line(result.coverage))
    return lines


def raw_output(result: SuiteExecutionResult) -> str:
    parts = [text for text in (result.stdout, result.stderr) if text.strip()]
    text = "\n".join(parts)
    text = re.sub(r"^(\s*\n)+", "", text).rstrip()
    return text or NO_OUTPUT


def render_result(result: SuiteExecutionResult, judgement: Judgement, ledger_text: str,
                  collection: Collection | None = None) -> str:
    lines = [*observation_lines(result, judgement, collection), ledger_text]
    return "\n".join(lines) + "\n\n" + raw_output(result)


NO_CURRENT_ITEM_LEDGER = (
    "TDD ledger: no sub-requirement is current, so the phase rules do not apply and this run is "
    "not evidence for a cycle."
)


def ledger_line(before: PhaseLedger, after: PhaseLedger, judgement: Judgement) -> str:
    phase = TddPhase(before.phase)
    rule = PHASE_RULES[phase]
    stated = f" Also observed: {'; '.join(judgement.stated)}." if judgement.stated else ""
    if phase == TddPhase.RED:
        if after.phase != TddPhase.RED:
            return f"TDD ledger: RED → GREEN. {rule}: they changed, and this run counts.{stated}"
        blocking = [fact for fact in judgement.unmet if fact in (NOT_RUN, UNDECLARED)]
        why = ", ".join(blocking) if blocking else "they have not changed"
        return f"TDD ledger: still RED. {rule}: {why}.{stated}"
    if judgement.unmet:
        return f"TDD ledger: still {phase.value}. {rule}: {', '.join(judgement.unmet)}.{stated}"
    if phase == TddPhase.GREEN:
        return f"TDD ledger: GREEN → REFACTOR. {rule}: this run met it.{stated}"
    return (f"TDD ledger: REFACTOR passed, so this sub-requirement's cycle is complete. {rule}: this run met it."
            f"{stated}")


def item_test_files(hashes: Mapping[str, str] | None,
                    item_hashes: Mapping[str, str] | None) -> frozenset[str] | None:
    if hashes is None or item_hashes is None:
        return None
    return frozenset(path for path in hashes if file_changed(path, hashes, item_hashes))


def next_test_floor(floor: TestFloor | None, record: TestRunRecord, judgement: Judgement, red_counted: bool,
                    item_hashes: Mapping[str, str] | None,
                    hashes: Mapping[str, str] | None) -> TestFloor | None:
    if not record.tests or record.file_tests is None:
        return floor
    ran = dict(record.file_tests)
    if record.phase == TddPhase.RED and red_counted and floor is not None:
        merged = {path: ran.get(path, 0) if file_changed(path, hashes, item_hashes)
                  else max(floor.count(path), ran.get(path, 0))
                  for path in {*dict(floor.files), *ran}}
        return TestFloor.of(merged, record.test_fingerprint)
    if floor is None or record.tests >= floor.total:
        return TestFloor.of(ran, record.test_fingerprint)
    if record.phase == TddPhase.REFACTOR and judgement.meets_phase:
        return TestFloor.of(ran, record.test_fingerprint)
    return floor


def run_tests_output(exec_result: SuiteExecutionResult, phase: TddPhase | None) -> dict[str, Any]:
    report = exec_result.report
    coverage = exec_result.coverage
    return {
        "exitCode": exec_result.exit_code,
        "tests": report.tests if report is not None else None,
        "failures": report.failures if report is not None else None,
        "errors": report.errors if report is not None else None,
        "skipped": report.skipped if report is not None else None,
        "coverage": coverage.percent if coverage.status == CoverageStatus.MEASURED else None,
        "phase": phase.value if phase is not None else None,
    }


def build_run_tests_tool(test_runner: TestRunner | None = None) -> BuiltTool:
    runner_fn: Any = test_runner if test_runner is not None else _default_test_runner

    async def call_run_tests(input_args: dict[str, Any], context: ToolContext) -> ToolResult:
        before = context.get_app_state()
        config = before.project_config
        if config is None and before.tdd_plan.current is not None:
            note = invalid_project_config_note(before.project_config_issues)
            reason = f"{NO_TEST_COMMAND}.{note}" if note else NO_TEST_COMMAND
            return ToolResult(
                content=f"RunTests could not run the tests: {reason}\nTDD ledger: unchanged.",
                is_error=True)
        try:
            res = runner_fn(context)
            exec_result: SuiteExecutionResult = await res if inspect.isawaitable(res) else res
        except RunTestsUnavailable as exc:
            return ToolResult(content=f"RunTests could not run the tests: {exc}\nTDD ledger: unchanged.", is_error=True)

        workspace = getattr(context, "workspace", None)
        rules = config.rules if config is not None else None
        report = exec_result.report
        code = exec_result.exit_code
        collection = await asyncio.to_thread(observe_collection, workspace, rules, report, exec_result.listing)
        current = await asyncio.to_thread(fingerprint_test_files, workspace, config)
        hashes = await asyncio.to_thread(hash_test_files, workspace, config)
        state_now = context.get_app_state()
        phase = TddPhase(state_now.phase_ledger.phase)
        judgement = judge(code, report, collection, phase, state_now.test_floor, current,
                          report_problem=exec_result.report_problem,
                          red_scope=item_test_files(hashes, state_now.tdd_item_test_hashes))
        judged_phase = phase if state_now.tdd_plan.current is not None else None
        if judgement.outcome is None:
            return ToolResult(content=render_result(exec_result, judgement, NOT_EVIDENCE, collection), is_error=True,
                              exit_code=code, metadata=run_tests_output(exec_result, judged_phase))
        if not context.shares_app_state:
            return ToolResult(content=render_result(exec_result, judgement, BACKGROUND_LEDGER, collection),
                              is_error=judgement.is_error, exit_code=code,
                              metadata=run_tests_output(exec_result, judged_phase))

        before = context.get_app_state()
        changed = False
        if phase == TddPhase.RED:
            changed = have_tests_changed(current, before.tdd_item_test_baseline) and judgement.meets_phase
        observed = 0 if judgement.outcome == Outcome.PASSED and judgement.meets_phase else 1
        coverage = exec_result.coverage
        after = before.phase_ledger.with_test_result(observed, tests_changed=changed, coverage=coverage)

        record = TestRunRecord(command=exec_result.command, exit_code=code, stdout=exec_result.stdout,
                               stderr=exec_result.stderr, meaning=judgement.meaning, phase=phase,
                               tests=report.tests if report is not None else None, test_fingerprint=current,
                               file_tests=collection.counts if collection is not None else None)
        context.set_app_state(
            lambda s: replace(
                s, phase_ledger=s.phase_ledger.with_test_result(observed, tests_changed=changed, coverage=coverage),
                last_test_run=record,
                test_floor=next_test_floor(s.test_floor, record, judgement, changed, s.tdd_item_test_hashes, hashes))
        )
        line = (ledger_line(before.phase_ledger, after, judgement)
                if before.tdd_plan.current is not None else NO_CURRENT_ITEM_LEDGER)
        return ToolResult(content=render_result(exec_result, judgement, line, collection),
                          is_error=judgement.is_error, exit_code=code,
                          metadata=run_tests_output(exec_result, judged_phase))

    prompt_text = parse_markdown_frontmatter(PROMPT_PATH.read_text(encoding="utf-8"))[1]

    return build_tool(
        name="RunTests",
        prompt=prompt_text,
        render_tool_use_message=ui.render_tool_use_message,
        render_tool_result_message=ui.render_tool_result_message,
        input_schema={"type": "object", "properties": {}},
        description=lambda args: "Run the project's test suite",
        is_read_only=lambda args: True,
        is_concurrency_safe=lambda args: False,
        is_implementation_writer=False,
        is_test_writer=False,
        call=call_run_tests,
    )


RunTests = build_run_tests_tool()
