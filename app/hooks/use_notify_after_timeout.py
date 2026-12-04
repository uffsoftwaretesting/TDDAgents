from __future__ import annotations

import time

from app.bootstrap.state import get_last_interaction_time

DEFAULT_INTERACTION_THRESHOLD_MS = 6000


def get_time_since_last_interaction_ms() -> float:
    return (time.time() - get_last_interaction_time()) * 1000


def has_recent_interaction(threshold_ms: float) -> bool:
    return get_time_since_last_interaction_ms() < threshold_ms


def should_notify(threshold_ms: float) -> bool:
    return not has_recent_interaction(threshold_ms)


__all__ = ["DEFAULT_INTERACTION_THRESHOLD_MS", "get_time_since_last_interaction_ms", "has_recent_interaction",
           "should_notify"]
