from __future__ import annotations

import regex

_GRAPHEME = regex.compile(r"\X")


def graphemes(text: str) -> list[str]:
    return _GRAPHEME.findall(text)


def first_grapheme(text: str) -> str:
    match = _GRAPHEME.match(text)
    return match.group(0) if match else ""


def last_grapheme(text: str) -> str:
    found = graphemes(text)
    return found[-1] if found else ""


__all__ = ["first_grapheme", "graphemes", "last_grapheme"]
