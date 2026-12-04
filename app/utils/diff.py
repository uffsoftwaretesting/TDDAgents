from __future__ import annotations

import difflib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

CONTEXT_LINES = 3


@dataclass(frozen=True, slots=True)
class FileEdit:
    old_string: str
    new_string: str
    replace_all: bool = False


def convert_leading_tabs_to_spaces(content: str) -> str:
    if "\t" not in content:
        return content
    lines = []
    for line in content.split("\n"):
        stripped = line.lstrip("\t")
        lines.append("  " * (len(line) - len(stripped)) + stripped)
    return "\n".join(lines)


NO_NEWLINE_MARKER = "\\ No newline at end of file"
_LINE_TOKEN = re.compile(r"[^\n]*\n|[^\n]+$")


def split_lines(text: str) -> list[str]:
    return _LINE_TOKEN.findall(text)


def _hunk_lines(sigil: str, tokens: Sequence[str]) -> list[str]:
    lines: list[str] = []
    for token in tokens:
        if token.endswith("\n"):
            lines.append(sigil + token[:-1])
        else:
            lines += [sigil + token, NO_NEWLINE_MARKER]
    return lines


def _structured_hunks(before: str, after: str) -> list[dict[str, Any]]:
    a, b = split_lines(before), split_lines(after)
    hunks: list[dict[str, Any]] = []
    for group in difflib.SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(CONTEXT_LINES):
        lines: list[str] = []
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                lines += _hunk_lines(" ", a[i1:i2])
                continue
            lines += _hunk_lines("-", a[i1:i2])
            lines += _hunk_lines("+", b[j1:j2])
        first, last = group[0], group[-1]
        hunks.append({"oldStart": first[1] + 1, "oldLines": last[2] - first[1],
                      "newStart": first[3] + 1, "newLines": last[4] - first[3], "lines": lines})
    return hunks


def _unified_range(start: int, length: int) -> str:
    if length == 0:
        return f"{start - 1},0"
    return str(start) if length == 1 else f"{start},{length}"


def format_hunk(hunk: Mapping[str, Any]) -> str:
    header = (f"@@ -{_unified_range(hunk['oldStart'], hunk['oldLines'])} "
              f"+{_unified_range(hunk['newStart'], hunk['newLines'])} @@")
    return "\n".join([header, *hunk["lines"]])


def get_structured_patch_for_display(file_contents: str, edits: Sequence[FileEdit]) -> list[dict[str, Any]]:
    before = convert_leading_tabs_to_spaces(file_contents)
    after = before
    for edit in edits:
        old = convert_leading_tabs_to_spaces(edit.old_string)
        new = convert_leading_tabs_to_spaces(edit.new_string)
        after = after.replace(old, new) if edit.replace_all else after.replace(old, new, 1)
    return _structured_hunks(before, after)


def get_structured_patch_from_contents(old_content: str, new_content: str) -> list[dict[str, Any]]:
    return _structured_hunks(old_content, new_content)


def get_patch_for_display(file_contents: str, edits: Sequence[FileEdit]) -> list[str]:
    return [format_hunk(hunk) for hunk in get_structured_patch_for_display(file_contents, edits)]


def get_patch_from_contents(old_content: str, new_content: str) -> list[str]:
    return [format_hunk(hunk) for hunk in get_structured_patch_from_contents(old_content, new_content)]


def render_hunks(hunks: Iterable[str]) -> str:
    return "\n".join(hunks)
