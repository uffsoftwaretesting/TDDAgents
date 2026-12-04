from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.bootstrap.state import get_session_trust_accepted
from app.services.mcp.config import get_global_config_path, get_project_config_key

logger = logging.getLogger(__name__)

HAS_TRUST_DIALOG_ACCEPTED = "hasTrustDialogAccepted"

ProjectConfig = dict[str, Any]

_TRUST_ACCEPTED: set[str] = set()


def normalize_path_for_config_key(path: str | Path) -> str:
    return os.path.normpath(str(path)).replace("\\", "/")


def get_global_config() -> dict[str, Any]:
    try:
        data = json.loads(get_global_config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


DEFAULT_PREFERRED_NOTIF_CHANNEL = "auto"
DEFAULT_MESSAGE_IDLE_NOTIF_THRESHOLD_MS = 60000


def get_preferred_notif_channel() -> str:
    channel = get_global_config().get("preferredNotifChannel")
    return channel if isinstance(channel, str) and channel else DEFAULT_PREFERRED_NOTIF_CHANNEL


def get_message_idle_notif_threshold_ms() -> int:
    value = get_global_config().get("messageIdleNotifThresholdMs")
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 \
        else DEFAULT_MESSAGE_IDLE_NOTIF_THRESHOLD_MS


def _projects(config: dict[str, Any]) -> dict[str, Any]:
    projects = config.get("projects")
    return projects if isinstance(projects, dict) else {}


def get_project_path_for_config(cwd: str | Path) -> str:
    return normalize_path_for_config_key(get_project_config_key(cwd))


def get_current_project_config(cwd: str | Path) -> ProjectConfig:
    entry = _projects(get_global_config()).get(get_project_path_for_config(cwd))
    return dict(entry) if isinstance(entry, dict) else {}


def save_current_project_config(cwd: str | Path, updater: Callable[[ProjectConfig], ProjectConfig]) -> None:
    key = get_project_path_for_config(cwd)
    config = get_global_config()
    projects = _projects(config)
    current = projects.get(key)
    current_entry: ProjectConfig = dict(current) if isinstance(current, dict) else {}
    updated = updater(dict(current_entry))
    if updated == current_entry:
        return
    config["projects"] = {**projects, key: updated}
    path = get_global_config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    except OSError as error:
        logger.error("Failed to save config with lock: %s", error)


def reset_trust_dialog_accepted_cache_for_testing() -> None:
    _TRUST_ACCEPTED.clear()


def check_has_trust_dialog_accepted(cwd: str | Path) -> bool:
    key = normalize_path_for_config_key(Path(cwd).resolve())
    if key in _TRUST_ACCEPTED:
        return True
    if _compute_trust_dialog_accepted(cwd):
        _TRUST_ACCEPTED.add(key)
        return True
    return False


def _compute_trust_dialog_accepted(cwd: str | Path) -> bool:
    if get_session_trust_accepted():
        return True
    projects = _projects(get_global_config())
    if _accepted(projects.get(get_project_path_for_config(cwd))):
        return True
    return _walk_up(projects, Path(cwd).resolve())


def is_path_trusted(directory: str | Path) -> bool:
    return _walk_up(_projects(get_global_config()), Path(directory).resolve())


def _accepted(entry: Any) -> bool:
    return isinstance(entry, dict) and bool(entry.get(HAS_TRUST_DIALOG_ACCEPTED))


def _walk_up(projects: dict[str, Any], start: Path) -> bool:
    return any(_accepted(projects.get(normalize_path_for_config_key(folder))) for folder in (start, *start.parents))


__all__ = [
    "DEFAULT_MESSAGE_IDLE_NOTIF_THRESHOLD_MS",
    "DEFAULT_PREFERRED_NOTIF_CHANNEL",
    "HAS_TRUST_DIALOG_ACCEPTED",
    "ProjectConfig",
    "check_has_trust_dialog_accepted",
    "get_current_project_config",
    "get_global_config",
    "get_message_idle_notif_threshold_ms",
    "get_preferred_notif_channel",
    "get_project_path_for_config",
    "is_path_trusted",
    "normalize_path_for_config_key",
    "reset_trust_dialog_accepted_cache_for_testing",
    "save_current_project_config",
]
