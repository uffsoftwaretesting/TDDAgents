from __future__ import annotations

import io
from typing import Any

from rich.console import Console
from rich.text import Text


def to_ansi(renderable: Any, width: int) -> str:
    out = io.StringIO()
    Console(file=out, force_terminal=True, color_system="truecolor", width=width, highlight=False,
            markup=False, emoji=False).print(renderable)
    return out.getvalue().rstrip("\n")


def plain_text(ansi: str) -> str:
    return Text.from_ansi(ansi).plain


__all__ = ["plain_text", "to_ansi"]
