from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from app.config.config import Config
from app.utils.session_environment import build_command
from app.workspace.base import (
    CommandResult,
    FileEntry,
    WorkspaceCancelled,
    WorkspaceKind,
    WorkspaceNotFound,
    WorkspacePathError,
    WorkspaceProviderError,
    WorkspaceTimeout,
    normalize_path,
)

logger = logging.getLogger("TDDOrchestrator.LocalWorkspace")


GIT_CEILING_ENV = "GIT_CEILING_DIRECTORIES"
SANDBOX_TMPDIR_ENV = "TDDAGENTS_TMPDIR"

WORKSPACES_DIR_ENV = "TDDAGENTS_WORKSPACES_DIR"
PROJECT_DIRNAME = "project"


def workspaces_root() -> Path:
    from app.utils.tool_result_storage import config_home

    override = os.environ.get(WORKSPACES_DIR_ENV)
    return (Path(override) if override else config_home() / "workspaces").expanduser().resolve()


def _same_path(a: str, b: str) -> bool:
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except (OSError, ValueError):
        return False


def orchestrator_free_environment(environ: Mapping[str, str], prefix: str = sys.prefix) -> dict[str, str]:
    result = dict(environ)
    own_bin = os.path.join(prefix, "bin")
    if "PATH" in result:
        result["PATH"] = os.pathsep.join(entry for entry in result["PATH"].split(os.pathsep)
                                         if not entry or not _same_path(entry, own_bin))
    if result.get("VIRTUAL_ENV") and _same_path(result["VIRTUAL_ENV"], prefix):
        del result["VIRTUAL_ENV"]
    return result


CANCEL_POLL_SECONDS = 0.1


def _wait_or_cancel(process: subprocess.Popen[bytes], limit: float, cancel: Any) -> int:
    if cancel is None:
        return process.wait(timeout=limit)
    deadline = time.monotonic() + limit
    while True:
        if cancel.cancelled and cancel.reason != "interrupt":
            raise WorkspaceCancelled("the command was interrupted")
        left = deadline - time.monotonic()
        if left <= 0:
            raise subprocess.TimeoutExpired(process.args, limit)
        try:
            return process.wait(timeout=min(CANCEL_POLL_SECONDS, left))
        except subprocess.TimeoutExpired:
            continue


def kill_process_group(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


class LocalShellProcess:
    def __init__(self, process: asyncio.subprocess.Process, on_exit: Callable[[], None] | None = None) -> None:
        self._process = process
        self._on_exit = on_exit

    @property
    def pid(self) -> int | None:
        return self._process.pid

    async def wait(self) -> int:
        code = await self._process.wait()
        on_exit, self._on_exit = self._on_exit, None
        if on_exit is not None:
            on_exit()
        return code

    def kill_tree(self) -> None:
        kill_process_group(self._process.pid)


class LocalWorkspace:
    kind: WorkspaceKind = "local"

    def __init__(
        self, root: str | os.PathLike[str], env: dict[str, str] | None = None,
        run_dir: str | os.PathLike[str] | None = None,
    ) -> None:
        self._root = Path(root).expanduser().resolve()
        self._root.mkdir(parents=True, exist_ok=True)
        self._env: dict[str, str] = dict(env or {})
        self._run_dir = Path(run_dir) if run_dir is not None else None
        self.sandbox_manager: Any = None

    @property
    def run_dir(self) -> Path:
        return self._run_dir if self._run_dir is not None else self._root.parent

    @classmethod
    def for_run(cls, thread_id: str, env: dict[str, str] | None = None) -> LocalWorkspace:
        run_dir = workspaces_root() / thread_id
        return cls(run_dir / PROJECT_DIRNAME, env=env, run_dir=run_dir)

    @property
    def root(self) -> Path:
        return self._root

    def resolve(self, path: str) -> Path:
        relative = normalize_path(path, str(self._root))
        candidate = self._root if relative == "." else self._root / relative

        try:
            resolved = candidate.resolve()
        except OSError as exc:
            raise WorkspacePathError(f"Could not resolve path '{path}': {exc}") from exc

        if resolved != self._root and self._root not in resolved.parents:
            raise WorkspacePathError(f"Path '{path}' escapes the workspace root.")

        return candidate

    def read_file(self, path: str) -> str:
        target = self.resolve(path)
        try:
            return target.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise WorkspaceNotFound(f"File not found: {path}") from exc
        except IsADirectoryError as exc:
            raise WorkspacePathError(f"Path is a directory, not a file: {path}") from exc
        except OSError as exc:
            raise WorkspaceProviderError(f"Could not read '{path}': {exc}") from exc

    def write_file(self, path: str, content: str) -> None:
        target = self.resolve(path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        except OSError as exc:
            raise WorkspaceProviderError(f"Could not write '{path}': {exc}") from exc

    def delete_file(self, path: str) -> None:
        target = self.resolve(path)
        if not target.exists() and not target.is_symlink():
            raise WorkspaceNotFound(f"File not found: {path}")
        try:
            if target.is_dir() and not target.is_symlink():
                import shutil

                shutil.rmtree(target)
            else:
                target.unlink()
        except OSError as exc:
            raise WorkspaceProviderError(f"Could not delete '{path}': {exc}") from exc

    def list_files(self, path: str = ".", depth: int = 1) -> list[FileEntry]:
        target = self.resolve(path)
        if not target.exists():
            raise WorkspaceNotFound(f"Directory not found: {path}")
        if not target.is_dir():
            raise WorkspacePathError(f"Path is not a directory: {path}")

        entries: list[FileEntry] = []
        for current, dirnames, filenames in os.walk(target):
            current_path = Path(current)
            child_depth = len(current_path.relative_to(target).parts) + 1

            if child_depth > depth:
                dirnames[:] = []
                continue

            children = sorted(dirnames) + sorted(filenames)
            if child_depth == depth:
                dirnames[:] = []

            for name in children:
                entry = current_path / name
                entries.append(
                    FileEntry(
                        path=entry.relative_to(self._root).as_posix(),
                        is_dir=entry.is_dir(),
                        size=entry.stat().st_size if entry.is_file() else 0,
                    )
                )

        return sorted(entries, key=lambda e: e.path)

    def walk_files(self, prune: Callable[[str], bool]) -> list[str]:
        files: list[str] = []
        for current, dirnames, filenames in os.walk(self._root):
            relative = Path(current).relative_to(self._root).as_posix()
            prefix = "" if relative == "." else f"{relative}/"
            dirnames[:] = sorted(name for name in dirnames if not prune(f"{prefix}{name}/"))
            files.extend(f"{prefix}{name}" for name in filenames)
        return sorted(files)

    def exists(self, path: str) -> bool:
        try:
            return self.resolve(path).exists()
        except WorkspacePathError:
            return False

    def move(self, old: str, new: str) -> None:
        source = self.resolve(old)
        destination = self.resolve(new)
        if not source.exists():
            raise WorkspaceNotFound(f"File not found: {old}")
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            source.rename(destination)
        except OSError as exc:
            raise WorkspaceProviderError(f"Could not move '{old}' to '{new}': {exc}") from exc

    def _environment(self, env: dict[str, str] | None = None) -> dict[str, str]:
        base = orchestrator_free_environment(os.environ)
        return {**base, **self._env, **(env or {}), GIT_CEILING_ENV: str(self._root.parent)}

    def _sandbox(self) -> Any:
        if self.sandbox_manager is None:
            raise WorkspaceProviderError("A sandboxed command was requested, but no sandbox is attached")
        return self.sandbox_manager

    def _sandbox_environment(self, environment: dict[str, str]) -> dict[str, str]:
        tmpdir = str(self._sandbox().temp_dir)
        try:
            os.makedirs(tmpdir, mode=0o700, exist_ok=True)
        except OSError as exc:
            logger.debug("Failed to create %s directory: %s", tmpdir, exc)
        return {**environment, "TMPDIR": tmpdir, SANDBOX_TMPDIR_ENV: tmpdir, "TMPPREFIX": f"{tmpdir}/zsh"}

    def _argv(self, script: str, sandbox: bool) -> list[str]:
        if not sandbox:
            return ["/bin/bash", "-l", "-c", script]
        manager = self._sandbox()
        try:
            wrapped = manager.wrap_with_sandbox(script, "/bin/bash")
        except Exception as exc:
            raise WorkspaceProviderError(f"Could not sandbox the command: {exc}") from exc
        return ["/bin/bash", "-c", str(wrapped)]

    def _cleanup_after_command(self) -> None:
        manager = self.sandbox_manager
        if manager is not None:
            manager.cleanup_after_command()

    def execute(
        self,
        cmd: str,
        timeout: float | None = None,
        env: dict[str, str] | None = None,
        sandbox: bool = False,
        cancel: Any = None,
    ) -> CommandResult:
        limit = timeout if timeout is not None else Config.COMMAND_TIMEOUT
        environment = self._environment(env)
        if sandbox:
            environment = self._sandbox_environment(environment)
        started = time.monotonic()
        script = build_command(cmd, environment)
        argv = self._argv(script, sandbox)

        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            try:
                process = subprocess.Popen(
                    argv,
                    cwd=str(self._root),
                    env=environment,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=err,
                    start_new_session=True,
                )
            except OSError as exc:
                if sandbox:
                    self._cleanup_after_command()
                raise WorkspaceProviderError(f"Could not run local command '{cmd}': {exc}") from exc
            try:
                code = _wait_or_cancel(process, limit, cancel)
            except subprocess.TimeoutExpired as exc:
                kill_process_group(process.pid)
                process.wait()
                raise WorkspaceTimeout(f"Local command exceeded {limit}s: {cmd}") from exc
            except WorkspaceCancelled:
                kill_process_group(process.pid)
                process.wait()
                raise
            finally:
                if sandbox:
                    self._cleanup_after_command()
            out.seek(0)
            err.seek(0)
            stdout = out.read().decode("utf-8", errors="replace")
            stderr = err.read().decode("utf-8", errors="replace")

        return CommandResult(
            stdout=stdout,
            stderr=stderr,
            exit_code=code,
            duration=time.monotonic() - started,
            workspace="local",
        )

    async def spawn(
        self, cmd: str, *, output_fd: int, cwd: str | None = None, cwd_file: str | None = None,
        sandbox: bool = False,
    ) -> LocalShellProcess:
        environment = self._environment()
        if sandbox:
            environment = self._sandbox_environment(environment)
        script = build_command(cmd, environment, cwd_file)
        argv = self._argv(script, sandbox)
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=cwd or str(self._root),
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=output_fd,
                stderr=output_fd,
                start_new_session=True,
            )
        except OSError as exc:
            if sandbox:
                self._cleanup_after_command()
            raise WorkspaceProviderError(f"Could not run local command '{cmd}': {exc}") from exc
        return LocalShellProcess(process, self._cleanup_after_command if sandbox else None)
