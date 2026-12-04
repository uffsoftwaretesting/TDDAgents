from __future__ import annotations

import os
import posixpath
from dataclasses import dataclass, field
from xml.etree import ElementTree

from app.tdd.project_config import project_relative_path


@dataclass(frozen=True, slots=True)
class FailedCase:
    outcome: str
    classname: str
    name: str
    file: str | None = None
    message: str | None = None
    __test__ = False

    @property
    def label(self) -> str:
        parts = [part for part in (self.classname, self.name) if part]
        if len(parts) == 2 and parts[0] == parts[1]:
            parts = parts[:1]
        return " > ".join(parts)


@dataclass(frozen=True, slots=True)
class JUnitReport:
    tests: int
    failures: int = 0
    errors: int = 0
    skipped: int = 0
    files: frozenset[str] | None = None
    failed_cases: tuple[FailedCase, ...] = ()
    named: frozenset[str] = field(default=frozenset(), compare=False)
    named_counts: tuple[tuple[str, int], ...] = field(default=(), compare=False)
    unnamed: tuple[tuple[str, ...], ...] = field(default=(), compare=False)
    __test__ = False

    @property
    def passed(self) -> int:
        return self.tests - self.failures - self.errors - self.skipped


def _tag(element: ElementTree.Element) -> str:
    return str(element.tag).rsplit("}", 1)[-1]


def _child_tags(element: ElementTree.Element) -> set[str]:
    return {_tag(child) for child in element}


def _first_line(text: str | None) -> str | None:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return None


def _failed_case(case: ElementTree.Element, outcome: str, file: str | None) -> FailedCase:
    child = next(child for child in case if _tag(child) == outcome)
    return FailedCase(outcome=outcome, classname=(case.get("classname") or "").strip(),
                      name=(case.get("name") or "").strip(), file=file,
                      message=_first_line(child.get("message")) or _first_line(child.text))


def _normalize_file(name: str, root: str | os.PathLike[str] | None) -> str:
    cleaned = name.strip().replace("\\", "/")
    if posixpath.isabs(cleaned):
        relative = project_relative_path(cleaned, root)
        return relative if relative is not None else posixpath.normpath(cleaned)
    return posixpath.normpath(cleaned)


def _candidates(classname: str | None, suites: tuple[str, ...],
                root: str | os.PathLike[str] | None) -> tuple[str, ...]:
    names: list[str] = []
    for name in (classname or "", *suites):
        if name.strip():
            normalized = _normalize_file(name, root)
            if normalized not in names:
                names.append(normalized)
    return tuple(names)


def junit_report_problem(text: str | None) -> str | None:
    if text is None:
        return None
    if not text.strip():
        return "the file is empty"
    try:
        document = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        return f"not valid XML: {exc}"
    if _tag(document) not in ("testsuites", "testsuite", "testcase"):
        return f"its root element is <{_tag(document)}>, not <testsuites>, <testsuite> or <testcase>"
    return None


def parse_junit_report(text: str | None, root: str | os.PathLike[str] | None = None) -> JUnitReport | None:
    if not text or not text.strip():
        return None
    try:
        document = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return None
    if _tag(document) not in ("testsuites", "testsuite", "testcase"):
        return None
    counts = {"tests": 0, "failure": 0, "error": 0, "skipped": 0}
    files: set[str] = set()
    per_file: dict[str, int] = {}
    failed: list[FailedCase] = []
    unnamed: list[tuple[str, ...]] = []
    pending: list[tuple[ElementTree.Element, str | None, tuple[str, ...]]] = [(document, None, ())]
    while pending:
        element, inherited, suites = pending.pop()
        tag = _tag(element)
        if tag == "testcase":
            counts["tests"] += 1
            outcome = next((kind for kind in ("failure", "error", "skipped") if kind in _child_tags(element)), None)
            name = element.get("file") or inherited
            file = _normalize_file(name, root) if name and name.strip() else None
            if outcome is not None:
                counts[outcome] += 1
                if outcome != "skipped":
                    failed.append(_failed_case(element, outcome, file))
            if file is not None:
                files.add(file)
                per_file[file] = per_file.get(file, 0) + 1
            else:
                unnamed.append(_candidates(element.get("classname"), suites, root))
            continue
        here = element.get("file") if tag == "testsuite" else None
        names = (element.get("name") or "", *suites) if tag == "testsuite" else suites
        pending.extend((child, here or inherited, names) for child in reversed(element))
    return JUnitReport(
        tests=counts["tests"], failures=counts["failure"], errors=counts["error"], skipped=counts["skipped"],
        files=None if unnamed or not files else frozenset(files), failed_cases=tuple(failed),
        named=frozenset(files), named_counts=tuple(sorted(per_file.items())), unnamed=tuple(unnamed),
    )


__all__ = ["FailedCase", "JUnitReport", "junit_report_problem", "parse_junit_report"]
