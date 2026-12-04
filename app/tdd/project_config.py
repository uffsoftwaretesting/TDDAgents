from __future__ import annotations

import json
import logging
import os
import posixpath
from dataclasses import dataclass, field
from typing import Any

import pathspec

from app.utils.debug import TERMINAL

logger = logging.getLogger("TDDOrchestrator.ProjectConfig")

PROJECT_CONFIG_FILE = ".tddagents/project.json"
PROJECT_CONFIG_VERSION = 1
REPORTS_DIR = ".tddagents/reports"
JUNIT_REPORT_ENV = "TDDAGENTS_JUNIT_REPORT"
COVERAGE_REPORT_ENV = "TDDAGENTS_COVERAGE_REPORT"
DEFAULT_JUNIT_REPORT = f"{REPORTS_DIR}/junit.xml"
COVERAGE_FORMATS: dict[str, str] = {
    "cobertura": f"{REPORTS_DIR}/coverage.xml",
    "lcov": f"{REPORTS_DIR}/lcov.info",
}
PROJECT_CONFIG_SKILL = "tdd-project-config"
ALWAYS_EXCLUDED_DIRS = (".git", ".tddagents")

_KEYS = ("version", "setup", "test", "listTests", "junitReport", "coverageReport", "testFiles", "testSupportFiles",
         "manifestFiles", "exclude")
_COVERAGE_KEYS = ("path", "format")
_PATTERN_KEYS = ("testFiles", "testSupportFiles", "manifestFiles", "exclude")


@dataclass(frozen=True, slots=True)
class CoverageReportConfig:
    format: str
    path: str | None = None

    @property
    def report_path(self) -> str:
        return self.path or COVERAGE_FORMATS[self.format]


@dataclass(frozen=True, slots=True)
class ProjectConfig:
    test: str
    test_files: tuple[str, ...]
    version: int = PROJECT_CONFIG_VERSION
    setup: str | None = None
    junit_report: str | None = None
    coverage_report: CoverageReportConfig | None = None
    test_support_files: tuple[str, ...] = ()
    manifest_files: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    list_tests: str | None = None
    _rules: list[TestFileRules] = field(default_factory=list, init=False, compare=False, repr=False)

    @property
    def junit_report_path(self) -> str:
        return self.junit_report or DEFAULT_JUNIT_REPORT

    @property
    def rules(self) -> TestFileRules:
        if not self._rules:
            self._rules.append(TestFileRules.of(self))
        return self._rules[0]

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"version": self.version}
        if self.setup is not None:
            data["setup"] = self.setup
        data["test"] = self.test
        if self.list_tests is not None:
            data["listTests"] = self.list_tests
        if self.junit_report is not None:
            data["junitReport"] = self.junit_report
        if self.coverage_report is not None:
            coverage: dict[str, str] = {"format": self.coverage_report.format}
            if self.coverage_report.path is not None:
                coverage["path"] = self.coverage_report.path
            data["coverageReport"] = coverage
        data["testFiles"] = list(self.test_files)
        data["testSupportFiles"] = list(self.test_support_files)
        data["manifestFiles"] = list(self.manifest_files)
        data["exclude"] = list(self.exclude)
        return data

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n"


def _spec(patterns: tuple[str, ...]) -> pathspec.GitIgnoreSpec:
    return pathspec.GitIgnoreSpec.from_lines(patterns)


@dataclass(frozen=True, slots=True)
class TestFileRules:
    test_files: pathspec.GitIgnoreSpec
    test_support_files: pathspec.GitIgnoreSpec
    manifest_files: pathspec.GitIgnoreSpec
    excluded: pathspec.GitIgnoreSpec
    __test__ = False

    @classmethod
    def of(cls, config: ProjectConfig) -> TestFileRules:
        return cls(_spec(config.test_files), _spec(config.test_support_files), _spec(config.manifest_files),
                   _spec(config.exclude))

    def is_excluded(self, path: str) -> bool:
        if any(segment in ALWAYS_EXCLUDED_DIRS for segment in path.split("/")):
            return True
        return bool(self.excluded.match_file(path))

    def is_test_file(self, path: str) -> bool:
        return (not self.is_excluded(path) and bool(self.test_files.match_file(path))
                and not self.test_support_files.match_file(path))

    def is_support_file(self, path: str) -> bool:
        return not self.is_excluded(path) and bool(self.test_support_files.match_file(path))

    def is_test_code(self, path: str) -> bool:
        return self.is_test_file(path) or self.is_support_file(path)

    def is_manifest(self, path: str) -> bool:
        return bool(self.manifest_files.match_file(path))


def project_relative_path(path: str, root: str | os.PathLike[str] | None) -> str | None:
    expanded = os.path.expanduser(str(path).strip())
    if not expanded:
        return None
    if os.path.isabs(expanded):
        if root is None:
            return None
        relative = os.path.relpath(os.path.normpath(expanded), os.path.normpath(str(root)))
        if relative == ".." or relative.startswith("../"):
            relative = os.path.relpath(os.path.realpath(expanded), os.path.realpath(str(root)))
    else:
        relative = expanded
    normalized = posixpath.normpath(relative.replace(os.sep, "/"))
    if normalized == ".." or normalized.startswith("../"):
        return None
    return normalized


def _check_report_path(value: Any, key: str, issues: list[str]) -> str | None:
    if not isinstance(value, str) or not value.strip():
        issues.append(f"`{key}` must be a non-empty path relative to the project root")
        return None
    normalized = posixpath.normpath(value.strip())
    if posixpath.isabs(normalized) or normalized == ".." or normalized.startswith("../"):
        issues.append(f"`{key}` must be a path inside the project, relative to its root (got {value!r})")
        return None
    return normalized


def _check_patterns(data: dict[str, Any], key: str, issues: list[str], *, required: bool) -> tuple[str, ...]:
    if key not in data:
        if required:
            issues.append(f"`{key}` is required: a list of gitignore patterns relative to the project root")
        return ()
    value = data[key]
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        issues.append(f"`{key}` must be a list of non-empty gitignore patterns")
        return ()
    if required and not value:
        issues.append(f"`{key}` must name at least one pattern")
        return ()
    patterns = tuple(item.strip() for item in value)
    try:
        _spec(patterns)
    except Exception as exc:
        issues.append(f"`{key}` holds a pattern that is not a valid gitignore pattern: {exc}")
        return ()
    return patterns


_GLOB_CHARACTERS = frozenset("*?[\\")


def literal_prefix(pattern: str) -> str:
    components = pattern.strip().strip("/").split("/")
    literal: list[str] = []
    for component in components:
        if not component or _GLOB_CHARACTERS & set(component):
            break
        literal.append(component)
    return "/".join(literal)


def _overlaps(prefix: str, other: str) -> bool:
    return bool(prefix and other) and (prefix == other or other.startswith(f"{prefix}/")
                                       or prefix.startswith(f"{other}/"))


def _check_exclude(exclude: tuple[str, ...], test_files: tuple[str, ...], issues: list[str]) -> None:
    declared = [pattern for pattern in test_files if not pattern.startswith("!")]
    offending: list[str] = []
    for pattern in exclude:
        if not pattern.endswith("/"):
            offending.append(pattern)
            continue
        if pattern.startswith("!"):
            continue
        prefix = literal_prefix(pattern)
        spec = _spec((pattern,))
        for test in declared:
            literal = literal_prefix(test)
            whole = literal == test.strip().strip("/")
            if _overlaps(prefix, literal) or (whole and literal and spec.match_file(
                    f"{literal}/" if test.strip().endswith("/") else literal)):
                offending.append(pattern)
                break
    if offending:
        issues.append("`exclude` accepts generated directories only (patterns ending in `/` that cover no "
                      f"`testFiles` pattern): {', '.join(offending)}")


def _check_command(data: dict[str, Any], key: str, issues: list[str], *, required: bool) -> str | None:
    if key not in data:
        if required:
            issues.append(f"`{key}` is required: the shell command that runs the whole test suite")
        return None
    value = data[key]
    if not isinstance(value, str) or not value.strip():
        issues.append(f"`{key}` must be a non-empty shell command")
        return None
    return value.strip()


def _check_coverage(value: Any, issues: list[str]) -> CoverageReportConfig | None:
    if not isinstance(value, dict):
        issues.append("`coverageReport` must be an object with `format` and an optional `path`")
        return None
    unknown = sorted(set(value) - set(_COVERAGE_KEYS))
    if unknown:
        issues.append(f"`coverageReport` has unknown keys: {', '.join(unknown)}")
    fmt = value.get("format")
    if fmt not in COVERAGE_FORMATS:
        issues.append(f"`coverageReport.format` must be one of: {', '.join(COVERAGE_FORMATS)}")
    path = _check_report_path(value["path"], "coverageReport.path", issues) if "path" in value else None
    if fmt not in COVERAGE_FORMATS or unknown or ("path" in value and path is None):
        return None
    return CoverageReportConfig(format=str(fmt), path=path)


def parse_project_config(data: Any) -> tuple[ProjectConfig | None, tuple[str, ...]]:
    if not isinstance(data, dict):
        return None, ("the configuration must be a JSON object",)
    issues: list[str] = []
    unknown = sorted(set(data) - set(_KEYS))
    if unknown:
        issues.append(f"unknown keys: {', '.join(unknown)} (the keys are {', '.join(_KEYS)})")
    version = data.get("version")
    if version != PROJECT_CONFIG_VERSION or isinstance(version, bool):
        issues.append(f"`version` must be {PROJECT_CONFIG_VERSION}")
    test = _check_command(data, "test", issues, required=True)
    setup = _check_command(data, "setup", issues, required=False)
    list_tests = _check_command(data, "listTests", issues, required=False)
    junit = _check_report_path(data["junitReport"], "junitReport", issues) if "junitReport" in data else None
    coverage = _check_coverage(data["coverageReport"], issues) if "coverageReport" in data else None
    patterns = {key: _check_patterns(data, key, issues, required=key == "testFiles") for key in _PATTERN_KEYS}
    _check_exclude(patterns["exclude"], patterns["testFiles"], issues)
    if issues or test is None:
        return None, tuple(issues)
    return ProjectConfig(
        test=test, test_files=patterns["testFiles"], setup=setup, junit_report=junit, coverage_report=coverage,
        test_support_files=patterns["testSupportFiles"], manifest_files=patterns["manifestFiles"],
        exclude=patterns["exclude"], list_tests=list_tests,
    ), ()


def parse_project_config_text(text: str) -> tuple[ProjectConfig | None, tuple[str, ...]]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        return None, (f"the configuration is not valid JSON: {exc}",)
    return parse_project_config(data)


def load_project_config(workspace: Any) -> ProjectConfig | None:
    reader = getattr(workspace, "read_file", None)
    if not callable(reader):
        return None
    try:
        text = str(reader(PROJECT_CONFIG_FILE))
    except Exception:
        return None
    config, issues = parse_project_config_text(text)
    if config is None:
        logger.warning("Ignoring invalid %s: %s", PROJECT_CONFIG_FILE, "; ".join(issues), extra=TERMINAL)
    return config


def invalid_project_config_note(issues: tuple[str, ...]) -> str:
    if not issues:
        return ""
    return f" {PROJECT_CONFIG_FILE} is invalid, so it declares nothing: {'; '.join(issues)}."


def save_project_config(workspace: Any, config: ProjectConfig) -> None:
    workspace.write_file(PROJECT_CONFIG_FILE, config.to_json())


__all__ = [
    "ALWAYS_EXCLUDED_DIRS",
    "COVERAGE_FORMATS",
    "COVERAGE_REPORT_ENV",
    "DEFAULT_JUNIT_REPORT",
    "JUNIT_REPORT_ENV",
    "PROJECT_CONFIG_FILE",
    "PROJECT_CONFIG_SKILL",
    "PROJECT_CONFIG_VERSION",
    "REPORTS_DIR",
    "CoverageReportConfig",
    "ProjectConfig",
    "TestFileRules",
    "invalid_project_config_note",
    "literal_prefix",
    "load_project_config",
    "parse_project_config",
    "parse_project_config_text",
    "project_relative_path",
    "save_project_config",
]
