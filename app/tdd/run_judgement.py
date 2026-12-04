from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.tdd.collection_gate import Collection
from app.tdd.junit_report import JUnitReport
from app.tdd.ledger import TddPhase, TestFloor


class Outcome(Enum):
    PASSED = "passed"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ExitSemantic:
    meaning: str
    is_error: bool
    completed: bool


SHELL_EXIT_SEMANTICS: dict[int, ExitSemantic] = {
    0: ExitSemantic("the test command completed", False, True),
    126: ExitSemantic("the test command is not executable", True, False),
    127: ExitSemantic("the test command was not found", True, False),
}

SIGNAL_EXIT_BASE = 128


def exit_semantic(exit_code: int) -> ExitSemantic:
    known = SHELL_EXIT_SEMANTICS.get(exit_code)
    if known is not None:
        return known
    if exit_code >= SIGNAL_EXIT_BASE or exit_code < 0:
        signal = exit_code - SIGNAL_EXIT_BASE if exit_code >= SIGNAL_EXIT_BASE else -exit_code
        return ExitSemantic(f"the test command was killed by signal {signal}", True, False)
    return ExitSemantic("the test command failed", False, True)


NO_REPORT = "the test command wrote no JUnit report"
UNREADABLE_REPORT = "the JUnit report the test command wrote is not readable"
NO_TESTS = "the JUnit report records no tests"
NOT_RUN = "a declared test file did not run"
UNDECLARED = "a file the run ran is not a declared test file"


@dataclass(frozen=True, slots=True)
class Judgement:
    exit_code: int
    meaning: str
    outcome: Outcome | None
    is_error: bool
    not_evidence: str | None
    unmet: tuple[str, ...]
    uncollected: tuple[str, ...] | None
    meets_phase: bool
    undeclared: tuple[str, ...] = ()
    stated: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return self.outcome == Outcome.PASSED and not self.unmet


def floor_fact(tests: int, floor: TestFloor, counts: tuple[tuple[str, int], ...] | None = None) -> str:
    fact = f"the run records {tests} tests, fewer than the {floor.total} earlier runs recorded"
    if counts is None:
        return fact
    ran = dict(counts)
    short = [f"{path}: {ran.get(path, 0)} of {count}" for path, count in floor.files if ran.get(path, 0) < count]
    return f"{fact} ({', '.join(short)})" if short else fact


FLOOR_ACCEPTED = "and the test files changed since the floor was recorded"


def judge(exit_code: int, report: JUnitReport | None, collection: Collection | None,
          phase: TddPhase, floor: TestFloor | None = None, test_fingerprint: str | None = None,
          red_scope: frozenset[str] | None = None, report_problem: str | None = None) -> Judgement:
    semantic = exit_semantic(exit_code)
    if semantic.is_error:
        return Judgement(exit_code, semantic.meaning, None, True, None, (semantic.meaning,), None, False)
    if exit_code == 0 and (report is None or report.tests == 0):
        reason = NO_TESTS if report is not None else (
            f"{UNREADABLE_REPORT} ({report_problem})" if report_problem is not None else NO_REPORT)
        return Judgement(exit_code, semantic.meaning, None, True, reason, (reason,), None, False)
    unmet: list[str] = []
    if exit_code != 0:
        unmet.append(f"the test command exited {exit_code}")
    if report is not None:
        if report.failures:
            unmet.append(f"{report.failures} test(s) failed")
        if report.errors:
            unmet.append(f"{report.errors} test(s) errored")
        if report.skipped:
            unmet.append(f"{report.skipped} test(s) were skipped")
    left_out = collection.uncollected if collection is not None else None
    if phase == TddPhase.RED and left_out and red_scope is not None:
        left_out = tuple(path for path in left_out if path in red_scope)
    undeclared = collection.undeclared if collection is not None else ()
    unknown = collection.unknown if collection is not None else ()
    unmet.extend(unknown)
    blocking = [fact for fact, held in ((NOT_RUN, bool(left_out)), (UNDECLARED, bool(undeclared))) if held]
    unmet.extend(blocking)
    failed = exit_code != 0 or (report is not None and (report.failures or report.errors))
    outcome = Outcome.FAILED if failed else Outcome.PASSED
    stated = list(unknown) if phase == TddPhase.RED else []
    if report is not None and floor is not None and report.tests < floor.total:
        fact = floor_fact(report.tests, floor, collection.counts if collection is not None else None)
        if phase == TddPhase.GREEN:
            unmet.append(fact)
        elif phase == TddPhase.RED:
            stated.append(fact)
        elif test_fingerprint is not None and test_fingerprint != floor.test_fingerprint:
            stated.append(f"{fact}, {FLOOR_ACCEPTED}")
        else:
            unmet.append(fact)
    meets = not blocking if phase == TddPhase.RED else not unmet
    return Judgement(exit_code, semantic.meaning, outcome, False, None, tuple(unmet), left_out, meets, undeclared,
                     tuple(stated))


__all__ = [
    "FLOOR_ACCEPTED",
    "NOT_RUN",
    "NO_REPORT",
    "NO_TESTS",
    "SHELL_EXIT_SEMANTICS",
    "SIGNAL_EXIT_BASE",
    "UNDECLARED",
    "UNREADABLE_REPORT",
    "ExitSemantic",
    "Judgement",
    "Outcome",
    "exit_semantic",
    "floor_fact",
    "judge",
]
