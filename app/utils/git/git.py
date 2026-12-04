from __future__ import annotations

import os
import shutil
import unicodedata


def find_git_root(start_path: str) -> str | None:
    current = os.path.abspath(start_path)
    while True:
        git_path = os.path.join(current, ".git")
        if os.path.isdir(git_path) or os.path.isfile(git_path):
            return unicodedata.normalize("NFC", current)
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


def git_exe() -> str:
    return shutil.which("git") or "git"


__all__ = ["find_git_root", "git_exe"]
