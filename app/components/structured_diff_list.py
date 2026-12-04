from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.components.structured_diff.fallback import format_diff

HUNK_SEPARATOR = "..."


def structured_diff_list(hunks: Sequence[Mapping[str, Any]]) -> list[str]:
    lines: list[str] = []
    for index, hunk in enumerate(hunks):
        if index:
            lines.append(HUNK_SEPARATOR)
        lines += format_diff(hunk.get("lines") or [], int(hunk.get("oldStart") or 0))
    return lines


__all__ = ["HUNK_SEPARATOR", "structured_diff_list"]
