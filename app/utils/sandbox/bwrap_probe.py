from __future__ import annotations

import subprocess

PROBE_ARGV = ("bwrap", "--ro-bind", "/", "/", "--unshare-net", "true")
PROBE_TIMEOUT_SECONDS = 10


def probe_bwrap() -> str | None:
    try:
        completed = subprocess.run(list(PROBE_ARGV), capture_output=True, text=True,
                                   timeout=PROBE_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"bubblewrap (bwrap) cannot create a sandbox: {error}"
    if completed.returncode == 0:
        return None
    first_line = next((line for line in completed.stderr.splitlines() if line.strip()), "")
    detail = first_line.strip() or f"exit {completed.returncode}"
    return f"bubblewrap (bwrap) cannot create a sandbox: {detail}"


__all__ = ["PROBE_ARGV", "PROBE_TIMEOUT_SECONDS", "probe_bwrap"]
