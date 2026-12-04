from __future__ import annotations

import shutil


def which_sync(binary: str, path: str | None = None) -> str | None:
    return shutil.which(binary, path=path)


__all__ = ["which_sync"]
