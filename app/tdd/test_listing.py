from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.tdd.project_config import ProjectConfig, project_relative_path


@dataclass(frozen=True, slots=True)
class TestListing:
    command: str
    exit_code: int | None
    files: frozenset[str] | None = None
    stdout: str = ""
    stderr: str = ""
    error: str | None = None
    __test__ = False

    @property
    def fact(self) -> str | None:
        if self.error is not None:
            return f"the listTests command could not be executed: {self.error}"
        if self.exit_code != 0:
            return f"the listTests command exited {self.exit_code}"
        return None


def parse_test_listing(stdout: str, root: str | os.PathLike[str] | None) -> frozenset[str]:
    files: set[str] = set()
    for line in stdout.splitlines():
        if not line.strip():
            continue
        relative = project_relative_path(line.strip().replace("\\", "/"), root)
        if relative is not None and relative != ".":
            files.add(relative)
    return frozenset(files)


def run_test_listing(ws: Any, config: ProjectConfig, *, timeout: float,
                     env: Mapping[str, str] | None = None, sandbox: bool = False) -> TestListing | None:
    command = config.list_tests
    if command is None:
        return None
    try:
        res = ws.execute(command, timeout=timeout, env=dict(env or {}), sandbox=sandbox)
    except Exception as exc:
        return TestListing(command=command, exit_code=None, error=str(exc) or type(exc).__name__)
    files = parse_test_listing(res.stdout, getattr(ws, "root", None)) if res.exit_code == 0 else None
    return TestListing(command=command, exit_code=res.exit_code, files=files, stdout=res.stdout, stderr=res.stderr)


__all__ = ["TestListing", "parse_test_listing", "run_test_listing"]
