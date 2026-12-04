from __future__ import annotations

import posixpath
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

WorkspaceKind = Literal["sandbox", "local"]


@dataclass(frozen=True)
class CommandResult:
    stdout: str
    stderr: str
    exit_code: int
    duration: float
    workspace: WorkspaceKind

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0


@dataclass(frozen=True)
class FileEntry:
    path: str
    is_dir: bool
    size: int


class WorkspaceError(Exception):
    ...


class WorkspacePathError(WorkspaceError):
    ...


class WorkspaceNotFound(WorkspaceError):
    ...


class WorkspaceTimeout(WorkspaceError):
    ...


class WorkspaceCancelled(WorkspaceError):
    ...


class WorkspaceRateLimited(WorkspaceError):
    ...


class WorkspaceAuthError(WorkspaceError):
    ...


class WorkspaceCapacityError(WorkspaceError):
    ...


class WorkspaceTemplateError(WorkspaceError):
    ...


class WorkspaceTransportError(WorkspaceError):
    ...


class WorkspaceProviderError(WorkspaceError):
    ...


def normalize_path(path: str, root: str | None = None) -> str:
    if path is None:
        raise WorkspacePathError("Path must not be None.")

    candidate = str(path).strip().replace("\\", "/")
    if not candidate:
        raise WorkspacePathError("Path must not be empty.")

    if candidate.startswith("/"):
        absolute = posixpath.normpath("/" + candidate.lstrip("/"))
        given = str(root).replace("\\", "/") if root is not None else ""
        if not given.startswith("/"):
            raise WorkspacePathError(f"Path '{path}' is absolute, and this workspace has no host root.")
        base = posixpath.normpath("/" + given.lstrip("/"))
        if absolute == base:
            return "."
        if not absolute.startswith(base.rstrip("/") + "/"):
            raise WorkspacePathError(f"Path '{path}' is outside the project ({base}).")
        candidate = absolute[len(base.rstrip("/")) + 1:]

    normalized = posixpath.normpath(candidate)

    if normalized == ".":
        return "."
    if normalized == ".." or normalized.startswith("../"):
        raise WorkspacePathError(
            f"Path '{path}' escapes the workspace root."
        )

    return normalized


def workspace_path(ws: object, path: str) -> str:
    root = getattr(ws, "root", None)
    return normalize_path(path, None if root is None else str(root))


class ShellProcess(Protocol):
    @property
    def pid(self) -> int | None: ...

    async def wait(self) -> int:
        ...

    def kill_tree(self) -> None:
        ...


@runtime_checkable
class Workspace(Protocol):
    kind: WorkspaceKind

    def read_file(self, path: str) -> str:
        ...

    def write_file(self, path: str, content: str) -> None:
        ...

    def delete_file(self, path: str) -> None:
        ...

    def list_files(self, path: str = ".", depth: int = 1) -> list[FileEntry]:
        ...

    def exists(self, path: str) -> bool:
        ...

    def move(self, old: str, new: str) -> None:
        ...

    def execute(
        self,
        cmd: str,
        timeout: float | None = None,
        env: dict[str, str] | None = None,
        sandbox: bool = False,
        cancel: Any = None,
    ) -> CommandResult:
        ...

    async def spawn(
        self, cmd: str, *, output_fd: int, cwd: str | None = None, cwd_file: str | None = None,
        sandbox: bool = False,
    ) -> ShellProcess:
        ...
