from __future__ import annotations

import re


def remove_sandbox_violation_tags(text: str) -> str:
    return re.sub(r"<sandbox_violations>[\s\S]*?</sandbox_violations>", "", text)


__all__ = ["remove_sandbox_violation_tags"]
