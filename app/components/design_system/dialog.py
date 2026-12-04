from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, Protocol


class DialogIO(Protocol):
    def write(self, text: str) -> None:
        ...

    async def ask(self, text: str, parse: Callable[[str], Any], retry: str, cancelled: Any) -> Any:
        ...


class Cancelled:
    def __repr__(self) -> str:
        return "CANCELLED"


CANCELLED = Cancelled()


def is_option_number(text: str) -> bool:
    return text.isascii() and text.isdigit()


def parse_choice(count: int, line: str) -> int | None:
    text = line.strip()
    if not is_option_number(text):
        return None
    index = int(text) - 1
    return index if 0 <= index < count else None


def render_options(labels: Sequence[str], descriptions: Sequence[str | None] | None = None) -> list[str]:
    described = descriptions or [None] * len(labels)
    return [f"  {i}. {label}" + (f" — {description}" if description else "")
            for i, (label, description) in enumerate(zip(labels, described, strict=True), start=1)]


def choice_hint(count: int, escape_action: str) -> str:
    return f"Choose 1-{count} · Esc to {escape_action}"


async def select(
    io: DialogIO,
    lines: Sequence[str],
    labels: Sequence[str],
    escape_action: str,
    descriptions: Sequence[str | None] | None = None,
) -> int | Cancelled:
    text = "\n".join([*lines, *render_options(labels, descriptions), choice_hint(len(labels), escape_action)])
    answer: int | Cancelled = await io.ask(
        text, lambda line: parse_choice(len(labels), line), f"Choose 1-{len(labels)}.", CANCELLED)
    return answer


__all__ = [
    "CANCELLED",
    "Cancelled",
    "DialogIO",
    "choice_hint",
    "is_option_number",
    "parse_choice",
    "render_options",
    "select",
]
