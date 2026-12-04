from __future__ import annotations

import os
import shlex
import sysconfig
import weakref
from pathlib import Path
from typing import Any

from app.workspace.base import WorkspaceTimeout

RIPGREP_PIP_SPEC = "ripgrep==15.1.0"

SANDBOX_RIPGREP_DIR = "/tmp/tddagents-ripgrep"

RIPGREP_TIMEOUT_SECONDS = 20

VERSION_PROBE_TIMEOUT_SECONDS = 5

CRITICAL_EXIT_CODES = (126, 127)


class RipgrepTimeoutError(Exception):
    ...


class RipgrepUnavailableError(Exception):
    ...


_status: weakref.WeakKeyDictionary[Any, bool] = weakref.WeakKeyDictionary()


def is_env_defined_falsy(value: str | None) -> bool:
    return value is not None and value.strip().lower() in ("0", "false", "no", "off")


def builtin_ripgrep_path() -> str:
    return str(Path(sysconfig.get_path("scripts")) / "rg")


def ripgrep_command(ws: Any) -> str:
    if is_env_defined_falsy(os.environ.get("USE_BUILTIN_RIPGREP")):
        return "rg"
    if getattr(ws, "kind", "local") == "local":
        return builtin_ripgrep_path()
    return f"{SANDBOX_RIPGREP_DIR}/bin/rg"


def _probe(ws: Any, command: str) -> bool:
    try:
        res = ws.execute(shlex.join([command, "--version"]), timeout=VERSION_PROBE_TIMEOUT_SECONDS)
    except Exception:
        return False
    return bool(res.exit_code == 0 and res.stdout.startswith("ripgrep "))


def provision_command() -> str:
    return shlex.join(
        ["python3", "-m", "pip", "install", "--quiet", "--target", SANDBOX_RIPGREP_DIR, RIPGREP_PIP_SPEC]
    )


def provision_sandbox_ripgrep(ws: Any) -> None:
    res = ws.execute(provision_command())
    if res.exit_code != 0:
        raise RipgrepUnavailableError(f"Could not install {RIPGREP_PIP_SPEC} in the sandbox: {res.stderr.strip()}")


def ensure_ripgrep(ws: Any) -> None:
    try:
        if _status.get(ws):
            return
    except TypeError:
        pass
    command = ripgrep_command(ws)
    working = _probe(ws, command)
    if not working and command.startswith(SANDBOX_RIPGREP_DIR):
        provision_sandbox_ripgrep(ws)
        working = _probe(ws, command)
    try:
        _status[ws] = working
    except TypeError:
        pass
    if not working:
        raise RipgrepUnavailableError(f"ripgrep is not available at {command}")


def get_ripgrep_status(ws: Any) -> tuple[str, str, bool | None]:
    command = ripgrep_command(ws)
    mode = "system" if command == "rg" else "builtin"
    try:
        working = _status.get(ws)
    except TypeError:
        working = None
    return mode, command, working


def _lines(stdout: str) -> list[str]:
    return [line.rstrip("\r") for line in stdout.strip().split("\n") if line.rstrip("\r")]


def _is_eagain(stderr: str) -> bool:
    return "os error 11" in stderr or "Resource temporarily unavailable" in stderr


def rip_grep(ws: Any, args: list[str], target: str) -> list[str]:
    ensure_ripgrep(ws)
    command = ripgrep_command(ws)
    single_thread = False
    while True:
        argv = [command, *(["-j", "1"] if single_thread else []), *args, target]
        try:
            res = ws.execute(shlex.join(argv), timeout=RIPGREP_TIMEOUT_SECONDS)
        except WorkspaceTimeout as exc:
            raise RipgrepTimeoutError(
                f"Ripgrep search timed out after {RIPGREP_TIMEOUT_SECONDS} seconds. The search may have "
                "matched files but did not complete in time. Try searching a more specific path or pattern."
            ) from exc
        if res.exit_code == 0:
            return _lines(res.stdout)
        if res.exit_code == 1:
            return []
        if res.exit_code in CRITICAL_EXIT_CODES:
            raise RipgrepUnavailableError(f"ripgrep could not be executed (exit {res.exit_code}): {res.stderr.strip()}")
        if not single_thread and _is_eagain(res.stderr):
            single_thread = True
            continue
        return _lines(res.stdout)


def to_relative_path(path: str) -> str:
    while path.startswith("./"):
        path = path[2:]
    return path


__all__ = [
    "RIPGREP_PIP_SPEC",
    "RipgrepTimeoutError",
    "RipgrepUnavailableError",
    "ensure_ripgrep",
    "provision_sandbox_ripgrep",
    "rip_grep",
    "ripgrep_command",
    "to_relative_path",
]
