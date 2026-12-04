from __future__ import annotations

import re
from dataclasses import dataclass

SGR_MOUSE_RE = re.compile(r"^\x1b\[<(\d+);(\d+);(\d+)([Mm])$")


@dataclass(frozen=True, slots=True)
class ParsedMouse:
    button: int
    action: str
    col: int
    row: int
    sequence: str


def parse_mouse_event(sequence: str) -> ParsedMouse | None:
    match = SGR_MOUSE_RE.match(sequence)
    if match is None:
        return None
    button = int(match.group(1))
    if button & 0x40:
        return None
    return ParsedMouse(button=button, action="press" if match.group(4) == "M" else "release",
                       col=int(match.group(2)), row=int(match.group(3)), sequence=sequence)


__all__ = ["SGR_MOUSE_RE", "ParsedMouse", "parse_mouse_event"]
