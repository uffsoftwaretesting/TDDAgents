from __future__ import annotations

import os
from collections.abc import Mapping

NO_FLICKER_ENV = "TDDAGENTS_NO_FLICKER"

_TRUTHY = ("1", "true", "yes", "on")
_FALSY = ("0", "false", "no", "off")


def is_fullscreen_env_enabled(env: Mapping[str, str] | None = None) -> bool:
    value = (os.environ if env is None else env).get(NO_FLICKER_ENV)
    if value is None:
        return False
    normalized = value.strip().lower()
    if normalized in _FALSY:
        return False
    return normalized in _TRUTHY


__all__ = ["NO_FLICKER_ENV", "is_fullscreen_env_enabled"]
