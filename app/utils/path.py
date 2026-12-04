from __future__ import annotations

import os
import posixpath
from collections.abc import Callable
from typing import Any

from app.utils.cwd import get_cwd, get_original_cwd_for


def tracked_cwd_offset(context: Any) -> str | None:
    cwd, original = get_cwd(context), get_original_cwd_for(context)
    if os.path.normpath(cwd) == os.path.normpath(original):
        return None
    relative = os.path.relpath(cwd, original)
    return cwd if relative.startswith("..") else relative


def expand_path(raw: str, context: Any) -> str:
    if not raw or os.path.isabs(raw) or raw.startswith("~"):
        return raw
    offset = tracked_cwd_offset(context)
    if offset is None:
        return raw
    return posixpath.normpath(posixpath.join(offset, raw))


def backfill_path(key: str, *, default_to_cwd: bool = False) -> Callable[[dict[str, Any], Any], None]:
    def backfill(input: dict[str, Any], context: Any) -> None:
        value = input.get(key)
        if isinstance(value, str) and value:
            input[key] = expand_path(value, context)
        elif default_to_cwd and value is None:
            offset = tracked_cwd_offset(context)
            if offset is not None:
                input[key] = offset

    return backfill
