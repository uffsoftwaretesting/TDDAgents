from __future__ import annotations

import subprocess

from app.utils.sandbox.runtime.sandbox_config import RipgrepConfig

RIPGREP_TIMEOUT_SECONDS = 10


class RipgrepError(RuntimeError):
    ...


def rip_grep(args: list[str], target: str, config: RipgrepConfig) -> list[str]:
    argv = [config.command, *(config.args or []), *args, target]
    executable = None
    if config.argv0:
        executable, argv[0] = argv[0], config.argv0
    try:
        completed = subprocess.run(argv, executable=executable, capture_output=True, text=True,
                                   timeout=RIPGREP_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RipgrepError(f"ripgrep failed: {error}") from error
    if completed.returncode == 0:
        return [line for line in completed.stdout.strip().split("\n") if line]
    if completed.returncode == 1:
        return []
    raise RipgrepError(f"ripgrep failed with exit code {completed.returncode}: {completed.stderr}")


__all__ = ["RIPGREP_TIMEOUT_SECONDS", "RipgrepError", "rip_grep"]
