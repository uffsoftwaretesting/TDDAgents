from __future__ import annotations

import os
import weakref
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_CWD: weakref.WeakKeyDictionary[Any, str] = weakref.WeakKeyDictionary()
_CWD_BY_ID: dict[int, str] = {}
_INLINE_PLUGINS: list[str] = []
_SESSION_TRUST_ACCEPTED: list[bool] = [False]
_FLAG_SETTINGS_INLINE: list[dict[str, Any] | None] = [None]


def set_flag_settings_inline(settings: Mapping[str, Any] | None) -> None:
    _FLAG_SETTINGS_INLINE[0] = dict(settings) if settings is not None else None


_FLAG_SETTINGS_PATH: list[str | None] = [None]


def set_flag_settings_path(path: str | None) -> None:
    _FLAG_SETTINGS_PATH[0] = path


def get_flag_settings_path() -> str | None:
    return _FLAG_SETTINGS_PATH[0]


def get_flag_settings_inline() -> dict[str, Any] | None:
    value = _FLAG_SETTINGS_INLINE[0]
    return dict(value) if value is not None else None


_LAST_INTERACTION_TIME: list[float] = [0.0]
_INTERACTION_TIME_DIRTY: list[bool] = [False]


def update_last_interaction_time(immediate: bool = False) -> None:
    if immediate:
        _flush_interaction_time_inner()
    else:
        _INTERACTION_TIME_DIRTY[0] = True


def flush_interaction_time() -> None:
    if _INTERACTION_TIME_DIRTY[0]:
        _flush_interaction_time_inner()


def _flush_interaction_time_inner() -> None:
    import time

    _LAST_INTERACTION_TIME[0] = time.time()
    _INTERACTION_TIME_DIRTY[0] = False


def get_last_interaction_time() -> float:
    return _LAST_INTERACTION_TIME[0]


def set_session_trust_accepted(accepted: bool) -> None:
    _SESSION_TRUST_ACCEPTED[0] = accepted


def get_session_trust_accepted() -> bool:
    return _SESSION_TRUST_ACCEPTED[0]


def set_inline_plugins(plugins: list[str]) -> None:
    _INLINE_PLUGINS[:] = plugins


def get_inline_plugins() -> list[str]:
    return list(_INLINE_PLUGINS)


def get_original_cwd(workspace: Any) -> str:
    root = getattr(workspace, "root", None)
    return str(root) if root is not None else os.getcwd()


def get_cwd_state(workspace: Any) -> str:
    if workspace is None:
        return os.getcwd()
    try:
        tracked = _CWD.get(workspace)
    except TypeError:
        tracked = _CWD_BY_ID.get(id(workspace))
    return tracked or get_original_cwd(workspace)


def set_cwd(workspace: Any, path: str) -> None:
    if workspace is None:
        return
    try:
        _CWD[workspace] = path
    except TypeError:
        _CWD_BY_ID[id(workspace)] = path


@dataclass(frozen=True, slots=True)
class SessionBootstrap:
    session_id: str = ""
    original_cwd: str | None = None
    is_interactive: bool = False

    def get_original_cwd(self) -> str:
        return self.original_cwd if self.original_cwd is not None else os.getcwd()

    def get_is_non_interactive_session(self) -> bool:
        return not self.is_interactive
