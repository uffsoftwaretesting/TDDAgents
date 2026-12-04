from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FileState:
    content: str
    offset: int | None = None
    limit: int | None = None
    is_partial_view: bool = False


__all__ = ["FileState"]
