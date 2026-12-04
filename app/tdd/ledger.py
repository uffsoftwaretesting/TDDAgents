from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from app.tdd.coverage_gate import UNAVAILABLE, CoverageReading


class TddPhase(StrEnum):
    RED = "RED"
    GREEN = "GREEN"
    REFACTOR = "REFACTOR"


@dataclass(frozen=True, slots=True)
class PhaseLedger:
    phase: TddPhase | str = TddPhase.RED
    tests_written: bool = False
    green_passed: bool = False
    refactor_passed: bool = False
    coverage: float | None = None

    def __post_init__(self) -> None:
        if isinstance(self.phase, str) and not isinstance(self.phase, TddPhase):
            try:
                object.__setattr__(self, "phase", TddPhase(self.phase))
            except ValueError:
                raise ValueError(
                    f"Invalid TDD phase: {self.phase!r}. Must be one of: "
                    f"{', '.join(p.value for p in TddPhase)}"
                )

    def with_test_result(
        self, exit_code: int, *, tests_changed: bool = False, coverage: CoverageReading = UNAVAILABLE,
    ) -> PhaseLedger:
        if self.phase == TddPhase.RED:
            if not tests_changed:
                return self
            return replace(self, phase=TddPhase.GREEN, tests_written=True, green_passed=False)
        if self.phase == TddPhase.GREEN:
            if exit_code != 0:
                return replace(self, green_passed=False)
            return replace(self, phase=TddPhase.REFACTOR, green_passed=True, refactor_passed=False,
                           coverage=coverage.percent)
        if exit_code != 0:
            return replace(self, refactor_passed=False)
        return replace(self, refactor_passed=True, coverage=coverage.percent)

    def transition_to(self, new_phase: TddPhase | str) -> PhaseLedger:
        target = TddPhase(new_phase) if isinstance(new_phase, str) else new_phase
        if target == TddPhase.RED:
            return PhaseLedger()
        if target == TddPhase.GREEN and not self.tests_written:
            raise ValueError("Cannot transition to GREEN before RED's tests were written and run.")
        if target == TddPhase.REFACTOR and not self.green_passed:
            raise ValueError("Cannot transition to REFACTOR before GREEN's tests passed.")
        return replace(self, phase=target)

    @property
    def is_cycle_complete(self) -> bool:
        return self.tests_written and self.green_passed and self.refactor_passed


@dataclass(frozen=True, slots=True)
class TestRunRecord:
    command: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    meaning: str = ""
    phase: TddPhase | None = None
    tests: int | None = None
    test_fingerprint: str | None = None
    file_tests: tuple[tuple[str, int], ...] | None = None
    __test__ = False


@dataclass(frozen=True, slots=True)
class TestFloor:
    files: tuple[tuple[str, int], ...]
    test_fingerprint: str | None = None
    __test__ = False

    @classmethod
    def of(cls, counts: Mapping[str, int], test_fingerprint: str | None) -> TestFloor | None:
        files = tuple(sorted((path, count) for path, count in counts.items() if count > 0))
        return cls(files, test_fingerprint) if files else None

    @property
    def total(self) -> int:
        return sum(count for _, count in self.files)

    def count(self, path: str) -> int:
        return dict(self.files).get(path, 0)
