from __future__ import annotations

import random
from collections.abc import Callable, Sequence

from app.utils.format import format_duration, format_number

STATUS_GLYPH = "⛨"
SHOW_TOKENS_AFTER_MS = 30_000
ARROW_DOWN = "↓"
INTERRUPT_HINT = "esc to interrupt"


def pick_spinner_verb(verbs: Sequence[str], choice: Callable[[Sequence[str]], str] = random.choice) -> str:
    return choice(verbs) if verbs else "Working"


def spinner_message(override: str | None, active_form: str | None, verb: str) -> str:
    return f"{override or active_form or verb}…"


def spinner_status_line(message: str, elapsed_ms: float, tokens: int, *, verbose: bool = False) -> str:
    parts: list[str] = []
    if verbose or elapsed_ms > SHOW_TOKENS_AFTER_MS:
        parts.append(format_duration(elapsed_ms))
        if tokens > 0:
            parts.append(f"{ARROW_DOWN} {format_number(tokens)} tokens")
    parts.append(INTERRUPT_HINT)
    return f"{STATUS_GLYPH} {message} ({' · '.join(parts)})"


__all__ = [
    "ARROW_DOWN",
    "INTERRUPT_HINT",
    "SHOW_TOKENS_AFTER_MS",
    "STATUS_GLYPH",
    "pick_spinner_verb",
    "spinner_message",
    "spinner_status_line",
]
