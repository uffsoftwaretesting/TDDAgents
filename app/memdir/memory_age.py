from __future__ import annotations

import math
import time

DAY_MS = 86_400_000


def memory_age_days(mtime_ms: float, now_ms: float | None = None) -> int:
    now = time.time() * 1000 if now_ms is None else now_ms
    return max(0, math.floor((now - mtime_ms) / DAY_MS))


def memory_age(mtime_ms: float, now_ms: float | None = None) -> str:
    days = memory_age_days(mtime_ms, now_ms)
    if days == 0:
        return "today"
    if days == 1:
        return "yesterday"
    return f"{days} days ago"


def memory_freshness_text(mtime_ms: float, now_ms: float | None = None) -> str:
    days = memory_age_days(mtime_ms, now_ms)
    if days <= 1:
        return ""
    return (
        f"This memory is {days} days old. "
        "Memories are point-in-time observations, not live state — "
        "claims about code behavior or file:line citations may be outdated. "
        "Verify against current code before asserting as fact."
    )


def memory_freshness_note(mtime_ms: float, now_ms: float | None = None) -> str:
    text = memory_freshness_text(mtime_ms, now_ms)
    return f"<system-reminder>{text}</system-reminder>\n" if text else ""
