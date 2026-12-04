from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

LineType = Literal["add", "remove", "nochange"]


@dataclass(frozen=True, slots=True)
class DiffLine:
    code: str
    type: LineType
    i: int


def transform_lines_to_objects(lines: Sequence[str]) -> list[tuple[str, LineType]]:
    objects: list[tuple[str, LineType]] = []
    for line in lines:
        kind: LineType = "add" if line.startswith("+") else "remove" if line.startswith("-") else "nochange"
        objects.append((line[1:], kind))
    return objects


def number_diff_lines(diff: Sequence[tuple[str, LineType]], start_line: int) -> list[DiffLine]:
    i = start_line
    result: list[DiffLine] = []
    queue = list(diff)
    while queue:
        code, kind = queue.pop(0)
        result.append(DiffLine(code, kind, i))
        if kind == "remove":
            removed = 0
            while queue and queue[0][1] == "remove":
                i += 1
                code, kind = queue.pop(0)
                result.append(DiffLine(code, kind, i))
                removed += 1
            i -= removed
        else:
            i += 1
    return result


def format_diff(lines: Sequence[str], starting_line_number: int) -> list[str]:
    numbered = number_diff_lines(transform_lines_to_objects(lines), starting_line_number)
    max_width = len(str(max((line.i for line in numbered), default=0))) + 1
    sigils = {"add": "+", "remove": "-", "nochange": " "}
    return [f"{str(line.i).rjust(max_width)} {sigils[line.type]}{line.code}" for line in numbered]


__all__ = ["DiffLine", "format_diff", "number_diff_lines", "transform_lines_to_objects"]
