from __future__ import annotations

import json
import logging
import os
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from app.utils.debug_filter import DebugFilter, parse_debug_filter, should_show_debug_message

DebugLogLevel = Literal["verbose", "debug", "info", "warn", "error"]

LEVEL_ORDER: dict[str, int] = {"verbose": 0, "debug": 1, "info": 2, "warn": 3, "error": 4}
DEBUG_LOG_LEVEL_ENV = "TDDAGENTS_DEBUG_LOG_LEVEL"
DEBUG_LOGS_DIR_ENV = "TDDAGENTS_DEBUG_LOGS_DIR"
APP_LOGGER_PREFIXES: tuple[str, ...] = ("app", "TDDOrchestrator", "TDDMain", "loop_runner")


@dataclass(slots=True)
class _DebugState:
    flag: bool = False
    filter_pattern: str | None = None
    file_path: str | None = None
    to_stderr: bool = False
    runtime_enabled: bool = False
    has_formatted_output: bool = False
    session_id: str = ""
    symlinked: str | None = None


_STATE = _DebugState(session_id=str(uuid.uuid4()))


def _is_env_truthy(value: str | None) -> bool:
    return value is not None and value.strip().lower() in ("1", "true", "yes", "on")


def _config_home() -> Path:
    override = os.environ.get("TDDAGENTS_CONFIG_DIR")
    return Path(override) if override else Path.home() / ".tddagents"


def configure_debug(
    debug: bool | str | None = None,
    *,
    debug_file: str | None = None,
    to_stderr: bool = False,
) -> None:
    _STATE.flag = bool(debug)
    _STATE.filter_pattern = debug if isinstance(debug, str) else None
    _STATE.file_path = debug_file
    _STATE.to_stderr = to_stderr
    _STATE.symlinked = None


def reset_debug_state() -> None:
    global _STATE
    _STATE = _DebugState(session_id=str(uuid.uuid4()))


def set_debug_session_id(session_id: str) -> None:
    _STATE.session_id = session_id
    _STATE.symlinked = None


def get_min_debug_log_level() -> str:
    raw = (os.environ.get(DEBUG_LOG_LEVEL_ENV) or "").lower().strip()
    return raw if raw in LEVEL_ORDER else "debug"


def is_debug_to_stderr() -> bool:
    return _STATE.to_stderr


def get_debug_file_path() -> str | None:
    return _STATE.file_path


def is_debug_mode() -> bool:
    return (
        _STATE.runtime_enabled
        or _is_env_truthy(os.environ.get("DEBUG"))
        or _is_env_truthy(os.environ.get("DEBUG_SDK"))
        or _STATE.flag
        or is_debug_to_stderr()
        or get_debug_file_path() is not None
    )


def enable_debug_logging() -> bool:
    was_active = is_debug_mode()
    _STATE.runtime_enabled = True
    return was_active


def get_debug_filter() -> DebugFilter | None:
    return parse_debug_filter(_STATE.filter_pattern)


def set_has_formatted_output(value: bool) -> None:
    _STATE.has_formatted_output = value


def get_has_formatted_output() -> bool:
    return _STATE.has_formatted_output


def _should_log_debug_message(message: str) -> bool:
    if not is_debug_mode():
        return False
    return should_show_debug_message(message, get_debug_filter())


def get_debug_log_path() -> str:
    return (
        get_debug_file_path()
        or os.environ.get(DEBUG_LOGS_DIR_ENV)
        or str(_config_home() / "debug" / f"{_STATE.session_id}.txt")
    )


def _update_latest_debug_log_symlink(path: str) -> None:
    if _STATE.symlinked == path:
        return
    _STATE.symlinked = path
    latest = Path(path).parent / "latest"
    try:
        latest.unlink(missing_ok=True)
        latest.symlink_to(path)
    except OSError:
        pass


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def log_for_debugging(message: str, *, level: DebugLogLevel = "debug") -> None:
    if LEVEL_ORDER[level] < LEVEL_ORDER[get_min_debug_log_level()]:
        return
    if not _should_log_debug_message(message):
        return
    if _STATE.has_formatted_output and "\n" in message:
        message = json.dumps(message)
    output = f"{_timestamp()} [{level.upper()}] {message.strip()}\n"
    if is_debug_to_stderr():
        sys.stderr.write(output)
        sys.stderr.flush()
        return
    path = get_debug_log_path()
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(output)
    except OSError:
        return
    _update_latest_debug_log_symlink(path)


_PY_LEVELS: tuple[tuple[int, DebugLogLevel], ...] = (
    (logging.ERROR, "error"),
    (logging.WARNING, "warn"),
    (logging.INFO, "info"),
    (logging.DEBUG, "debug"),
)


class DebugLogHandler(logging.Handler):
    def filter(self, record: logging.LogRecord) -> bool:
        return _is_app_record(record)

    def emit(self, record: logging.LogRecord) -> None:
        level: DebugLogLevel = "verbose"
        for threshold, name in _PY_LEVELS:
            if record.levelno >= threshold:
                level = name
                break
        try:
            message = record.getMessage()
        except Exception:
            return
        log_for_debugging(message, level=level)


TERMINAL: dict[str, bool] = {"terminal": True}
OFF_TERMINAL: dict[str, bool] = {"terminal": False}


def _is_app_record(record: logging.LogRecord) -> bool:
    return any(record.name == p or record.name.startswith(p + ".") for p in APP_LOGGER_PREFIXES)


class TerminalLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "terminal", None) is False:
            return False
        if record.levelno < logging.WARNING or not _is_app_record(record):
            return True
        return bool(getattr(record, "terminal", False))


TERMINAL_LOG_FORMAT = "%(message)s"


def terminal_log_handlers(root: logging.Logger | None = None) -> list[logging.StreamHandler[Any]]:
    return [handler for handler in (root or logging.getLogger()).handlers
            if type(handler) is logging.StreamHandler
            and getattr(handler, "stream", None) in (sys.stderr, sys.stdout, sys.__stderr__, sys.__stdout__)]


def install_terminal_log_filter(root: logging.Logger | None = None) -> None:
    for handler in terminal_log_handlers(root):
        if not any(isinstance(f, TerminalLogFilter) for f in handler.filters):
            handler.addFilter(TerminalLogFilter())


def route_terminal_logs(stream: Any, root: logging.Logger | None = None) -> Callable[[], None]:
    previous = [(handler, handler.setStream(stream)) for handler in terminal_log_handlers(root)]

    def restore() -> None:
        for handler, old in previous:
            if old is not None:
                handler.setStream(old)

    return restore


def install_debug_log_handler() -> DebugLogHandler | None:
    if not is_debug_mode():
        return None
    handler = DebugLogHandler()
    logging.getLogger().addHandler(handler)
    return handler


__all__ = [
    "APP_LOGGER_PREFIXES",
    "DEBUG_LOGS_DIR_ENV",
    "DEBUG_LOG_LEVEL_ENV",
    "LEVEL_ORDER",
    "OFF_TERMINAL",
    "TERMINAL",
    "TERMINAL_LOG_FORMAT",
    "DebugLogHandler",
    "DebugLogLevel",
    "TerminalLogFilter",
    "configure_debug",
    "enable_debug_logging",
    "get_debug_file_path",
    "get_debug_filter",
    "get_debug_log_path",
    "get_has_formatted_output",
    "get_min_debug_log_level",
    "install_debug_log_handler",
    "install_terminal_log_filter",
    "is_debug_mode",
    "is_debug_to_stderr",
    "log_for_debugging",
    "reset_debug_state",
    "route_terminal_logs",
    "set_debug_session_id",
    "set_has_formatted_output",
    "terminal_log_handlers",
]
