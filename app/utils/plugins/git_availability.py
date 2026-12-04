from __future__ import annotations

import shutil

_cached: bool | None = None


async def is_command_available(command: str) -> bool:
    try:
        return bool(shutil.which(command))
    except OSError:
        return False


async def check_git_available() -> bool:
    global _cached
    if _cached is None:
        _cached = await is_command_available("git")
    return _cached


def mark_git_unavailable() -> None:
    global _cached
    _cached = False


def clear_git_availability_cache() -> None:
    global _cached
    _cached = None


__all__ = ["check_git_available", "clear_git_availability_cache", "is_command_available", "mark_git_unavailable"]
