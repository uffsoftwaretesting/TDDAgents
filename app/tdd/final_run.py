from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.tdd.collection_gate import Collection, observe_collection
from app.tdd.ledger import TddPhase
from app.tdd.project_config import PROJECT_CONFIG_FILE, ProjectConfig, TestFileRules, load_project_config
from app.tdd.run_judgement import NOT_RUN, UNDECLARED, Judgement, judge
from app.tdd.run_tests_tool.run_tests_tool import (
    RunTestsUnavailable,
    SuiteExecutionResult,
    collection_lines,
    coverage_line,
    failed_case_lines,
    raw_output,
    report_line,
    run_suite,
)
from app.utils.ripgrep import RipgrepTimeoutError, RipgrepUnavailableError, rip_grep, to_relative_path
from app.utils.sandbox.sandbox_adapter import SandboxUnavailableError
from app.utils.session_environment import ENV_FILE_VAR
from app.utils.settings.settings import LOCAL_SETTINGS_FILENAME, SETTINGS_DIR, SETTINGS_FILENAME

FINAL_RUN_DIRNAME = "final-run"
UNSUPPORTED = "clean final run unsupported: the workspace is not a local folder"
NO_RIPGREP = "clean final run unsupported: ripgrep, which lists the project's files, could not run"
NO_CONFIG = "not run: the project declares no test command"


@dataclass(frozen=True, slots=True)
class FinalRun:
    summary: str
    lines: tuple[str, ...]


def max_command_timeout_seconds() -> float:
    from app.tools.bash_tool.bash_tool import get_max_bash_timeout_ms

    return get_max_bash_timeout_ms() / 1000


VCS_DIRECTORIES = (".git", ".svn", ".hg", ".bzr", ".jj", ".sl")

LISTING_ARGS = (
    "--files", "--follow", "--hidden", "--no-require-git", "--no-ignore-parent",
    *(arg for name in (*VCS_DIRECTORIES, ".tddagents") for arg in ("--glob", f"!{name}/")),
)


def _scrubbed(root: Path, run_dir: Path) -> Any:
    from app.workspace.local import LocalWorkspace

    return LocalWorkspace(root, env={ENV_FILE_VAR: ""}, run_dir=run_dir)


def project_files(source: Path, rules: TestFileRules) -> list[str]:
    listed = rip_grep(_scrubbed(source, source.parent), list(LISTING_ARGS), ".")
    return sorted({path for path in map(to_relative_path, listed) if not rules.is_excluded(path)})


def link_prefix(source: Path, path: str, seen: dict[str, bool]) -> str | None:
    parts = path.split("/")
    for end in range(1, len(parts) + 1):
        prefix = "/".join(parts[:end])
        if prefix not in seen:
            seen[prefix] = (source / prefix).is_symlink()
        if seen[prefix]:
            return prefix
    return None


def copy_project(source: Path, target: Path, rules: TestFileRules) -> None:
    target.mkdir(parents=True, exist_ok=True)
    seen: dict[str, bool] = {}
    linked: set[str] = set()
    for path in project_files(source, rules):
        link = link_prefix(source, path, seen)
        if link in linked:
            continue
        (target / (link or path)).parent.mkdir(parents=True, exist_ok=True)
        if link is None:
            shutil.copy2(source / path, target / path)
        else:
            linked.add(link)
            os.symlink(os.readlink(source / link), target / link, target_is_directory=(source / link).is_dir())
    config_file = source / PROJECT_CONFIG_FILE
    if config_file.is_file():
        (target / PROJECT_CONFIG_FILE).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(config_file, target / PROJECT_CONFIG_FILE)
    for name in (SETTINGS_FILENAME, LOCAL_SETTINGS_FILENAME):
        settings_file = source / SETTINGS_DIR / name
        if settings_file.is_file():
            (target / SETTINGS_DIR).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(settings_file, target / SETTINGS_DIR / name)


def _setup_lines(config: ProjectConfig, exit_code: int | None, output: str) -> list[str]:
    if config.setup is None:
        return ["Setup: none declared"]
    return [f"Setup: {config.setup}", f"Setup exit code: {exit_code}", "Setup output:", output or "(no output)"]


def _test_lines(result: SuiteExecutionResult, collection: Collection | None, meaning: str) -> list[str]:
    return [f"Test: {result.command}", f"Test exit code: {result.exit_code} ({meaning})",
            report_line(result.report, result.report_problem),
            *failed_case_lines(result.report), *collection_lines(collection), coverage_line(result.coverage)]


def _summary_facts(judgement: Judgement) -> list[str]:
    files = {NOT_RUN: judgement.uncollected or (), UNDECLARED: judgement.undeclared}
    return [f"{fact}: {', '.join(files[fact])}" if files.get(fact) else fact for fact in judgement.unmet]


def final_run_sandbox(target: Path, settings_path: str | None) -> Any:
    from app.utils.sandbox.sandbox_adapter import SandboxAdapter, SandboxUnavailableError
    from app.utils.settings.settings import SettingsLocations

    locations = SettingsLocations(project_root=target,
                                  flag_settings_path=Path(settings_path) if settings_path else None)
    sandbox = SandboxAdapter(locations, cwd_state=lambda: str(target))
    reason = sandbox.get_sandbox_unavailable_reason()
    if reason and sandbox.is_sandbox_required():
        raise SandboxUnavailableError(f"sandbox required but unavailable: {reason}")
    sandbox.initialize()
    return sandbox


def run_final(workspace: Any, run_dir: str | os.PathLike[str], *, settings_path: str | None = None) -> FinalRun:
    root = getattr(workspace, "root", None)
    if getattr(workspace, "kind", None) != "local" or root is None:
        return FinalRun(UNSUPPORTED, ())
    config = load_project_config(workspace)
    if config is None:
        return FinalRun(NO_CONFIG, ())
    base = Path(run_dir) / FINAL_RUN_DIRNAME
    target = base / "project"
    shutil.rmtree(base, ignore_errors=True)
    try:
        try:
            copy_project(Path(root), target, config.rules)
        except RipgrepUnavailableError as exc:
            return FinalRun(f"{NO_RIPGREP} ({exc})", ())
        except (OSError, RipgrepTimeoutError) as exc:
            return FinalRun(f"could not copy the project: {exc}", ())
        clean = _scrubbed(target, base)
        try:
            sandbox = final_run_sandbox(target, settings_path)
        except SandboxUnavailableError as exc:
            return FinalRun(f"NOT passing ({exc})", ())
        clean.sandbox_manager = sandbox
        sandboxed = sandbox.is_sandboxing_enabled()
        try:
            return _run_in(clean, config, sandboxed)
        finally:
            sandbox.reset()
    finally:
        shutil.rmtree(base, ignore_errors=True)


def _run_in(clean: Any, config: ProjectConfig, sandboxed: bool) -> FinalRun:
    timeout = max_command_timeout_seconds()
    setup_exit: int | None = None
    setup_output = ""
    if config.setup is not None:
        try:
            setup = clean.execute(config.setup, timeout=timeout, sandbox=sandboxed)
        except Exception as exc:
            return FinalRun(f"NOT passing (setup could not run: {exc})", tuple(_setup_lines(config, None, "")))
        setup_exit = setup.exit_code
        setup_output = "\n".join(text for text in (setup.stdout, setup.stderr) if text.strip()).rstrip()
        if setup_exit != 0:
            return FinalRun(f"NOT passing (setup exited {setup_exit})",
                            tuple(_setup_lines(config, setup_exit, setup_output)))
    try:
        result = run_suite(clean, config, timeout=timeout, sandbox=sandboxed)
    except RunTestsUnavailable as exc:
        return FinalRun(f"NOT passing (could not run the tests: {exc})",
                        tuple(_setup_lines(config, setup_exit, setup_output)))
    collection = observe_collection(clean, config.rules, result.report, result.listing)
    judgement = judge(result.exit_code, result.report, collection, TddPhase.GREEN,
                      report_problem=result.report_problem)
    verdict = "passed" if judgement.passed else "NOT passing"
    summary = f"{verdict} (exit {result.exit_code}: {judgement.meaning}, {result.coverage.describe()})"
    if judgement.unmet:
        summary += f"; {'; '.join(_summary_facts(judgement))}"
    lines = [*_setup_lines(config, setup_exit, setup_output), "-" * 80,
             *_test_lines(result, collection, judgement.meaning), "-" * 80, raw_output(result)]
    return FinalRun(summary, tuple(lines))


__all__ = ["FINAL_RUN_DIRNAME", "LISTING_ARGS", "NO_CONFIG", "NO_RIPGREP", "UNSUPPORTED", "VCS_DIRECTORIES",
           "FinalRun", "copy_project", "final_run_sandbox", "link_prefix", "project_files", "run_final"]
