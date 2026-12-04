from __future__ import annotations

import time

_timestamps: dict[str, float] = {}


def mark_internal_write(path: str) -> None:
    _timestamps[path] = time.monotonic()


def consume_internal_write(path: str, window_ms: int) -> bool:
    ts = _timestamps.get(path)
    if ts is not None and (time.monotonic() - ts) * 1000 < window_ms:
        del _timestamps[path]
        return True
    return False


def clear_internal_writes() -> None:
    _timestamps.clear()


__all__ = ["clear_internal_writes", "consume_internal_write", "mark_internal_write"]
