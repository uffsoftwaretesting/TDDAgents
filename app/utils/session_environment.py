from __future__ import annotations

import logging
import shlex
from collections.abc import Mapping
from pathlib import Path

logger = logging.getLogger("TDDOrchestrator.SessionEnvironment")

ENV_FILE_VAR = "TDDAGENTS_ENV_FILE"


def get_session_environment_script(environment: Mapping[str, str]) -> str | None:
    env_file = environment.get(ENV_FILE_VAR)
    if not env_file:
        return None
    try:
        script = Path(env_file).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except OSError as exc:
        logger.debug("Failed to read %s: %s", ENV_FILE_VAR, exc)
        return None
    return script or None


def build_command(command: str, environment: Mapping[str, str], cwd_file: str | None = None) -> str:
    parts: list[str] = []
    script = get_session_environment_script(environment)
    if script:
        parts.append(script)
    parts.append(f"eval {shlex.quote(command)}")
    if cwd_file is not None:
        parts.append(f"pwd -P >| {shlex.quote(cwd_file)}")
    return " && ".join(parts)


__all__ = ["ENV_FILE_VAR", "build_command", "get_session_environment_script"]
