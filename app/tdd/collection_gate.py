from __future__ import annotations

import posixpath
from dataclasses import dataclass
from typing import Any

from app.tdd.junit_report import JUnitReport
from app.tdd.project_config import TestFileRules
from app.tdd.suite_fingerprint import project_files
from app.tdd.test_listing import TestListing

NO_FILES = "the JUnit report names no test files"
UNLISTABLE = "the project's files could not be listed"


@dataclass(frozen=True, slots=True)
class Collection:
    ran: frozenset[str] | None
    uncollected: tuple[str, ...] | None
    undeclared: tuple[str, ...] = ()
    listing: TestListing | None = None
    counts: tuple[tuple[str, int], ...] | None = None

    @property
    def unknown(self) -> tuple[str, ...]:
        if self.uncollected is not None:
            return ()
        if self.ran is not None:
            return (UNLISTABLE,)
        listing_fact = self.listing.fact if self.listing is not None else None
        return (NO_FILES,) if listing_fact is None else (NO_FILES, listing_fact)


def project_test_files(workspace: Any, rules: TestFileRules) -> frozenset[str] | None:
    files = project_files(workspace, rules)
    if files is None:
        return None
    return frozenset(path for path in files if rules.is_test_file(path))


def resolve_counts(report: JUnitReport, listed: frozenset[str] | None,
                   rules: TestFileRules) -> dict[str, int] | None:
    counts = dict(report.named_counts)
    if report.unnamed and listed is None:
        return None
    for candidates in report.unnamed:
        named = next((name for name in candidates if name in (listed or ()) and not rules.is_excluded(name)), None)
        if named is None:
            return None
        counts[named] = counts.get(named, 0) + 1
    return counts or None


def resolve_ran(report: JUnitReport, listed: frozenset[str] | None, rules: TestFileRules) -> frozenset[str] | None:
    if not report.unnamed:
        return report.files
    counts = resolve_counts(report, listed, rules)
    return frozenset(counts) if counts is not None else None


def _inside_project(path: str) -> bool:
    return not posixpath.isabs(path) and path != ".." and not path.startswith("../")


def observe_collection(workspace: Any, rules: TestFileRules | None, report: JUnitReport | None,
                       listing: TestListing | None = None) -> Collection | None:
    if rules is None or report is None or not report.tests:
        return None
    files = project_files(workspace, rules)
    listed = frozenset(files) if files is not None else None
    ran = resolve_ran(report, listed, rules)
    resolved = resolve_counts(report, listed, rules) if ran is not None else None
    counts = tuple(sorted(resolved.items())) if resolved is not None else None
    if ran is None and listing is not None and listing.files is not None:
        ran = listing.files
    if ran is None:
        return Collection(None, None, (), listing)
    undeclared = tuple(sorted(path for path in ran if _inside_project(path) and not rules.is_test_code(path)))
    if listed is None:
        return Collection(ran, None, undeclared, listing, counts)
    expected = {path for path in listed if rules.is_test_file(path)}
    return Collection(ran, tuple(sorted(expected - ran)), undeclared, listing, counts)


__all__ = ["NO_FILES", "UNLISTABLE", "Collection", "observe_collection", "project_test_files", "resolve_counts",
           "resolve_ran"]
