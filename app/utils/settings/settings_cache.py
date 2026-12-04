from __future__ import annotations

from collections.abc import Mapping
from typing import Any

_plugin_settings_base: dict[str, Any] | None = None


def get_plugin_settings_base() -> dict[str, Any] | None:
    return _plugin_settings_base


def set_plugin_settings_base(settings: Mapping[str, Any] | None) -> None:
    global _plugin_settings_base
    _plugin_settings_base = dict(settings) if settings is not None else None


def clear_plugin_settings_base() -> None:
    global _plugin_settings_base
    _plugin_settings_base = None


__all__ = ["clear_plugin_settings_base", "get_plugin_settings_base", "set_plugin_settings_base"]
