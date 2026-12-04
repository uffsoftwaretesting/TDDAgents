from __future__ import annotations

import os

BASH_MAX_OUTPUT_DEFAULT = 30_000
BASH_MAX_OUTPUT_UPPER_LIMIT = 150_000


def get_max_output_length() -> int:
    raw = os.environ.get("BASH_MAX_OUTPUT_LENGTH")
    try:
        value = int(raw) if raw is not None else BASH_MAX_OUTPUT_DEFAULT
    except ValueError:
        return BASH_MAX_OUTPUT_DEFAULT
    if value <= 0:
        return BASH_MAX_OUTPUT_DEFAULT
    return min(value, BASH_MAX_OUTPUT_UPPER_LIMIT)
