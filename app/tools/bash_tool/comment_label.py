from __future__ import annotations

import re

_HASHES = re.compile(r"^#+\s*")


def extract_bash_comment_label(command: str) -> str | None:
    first_line = command.split("\n", 1)[0].strip()
    if not first_line.startswith("#") or first_line.startswith("#!"):
        return None
    return _HASHES.sub("", first_line) or None


__all__ = ["extract_bash_comment_label"]
