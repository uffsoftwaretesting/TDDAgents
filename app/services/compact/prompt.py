from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from app.utils.frontmatter_parser import parse_markdown_frontmatter, render_prompt

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts" / "compact"

COMPACT_FORBIDDEN_TOOLS: tuple[str, ...] = ("ReadFile", "Bash", "Grep", "Glob", "Edit", "WriteFile")


@cache
def _read(name: str) -> str:
    _, body = parse_markdown_frontmatter((PROMPTS_DIR / name).read_text(encoding="utf-8"))
    return body


COMPACT_SUMMARIZER_SYSTEM_PROMPT = _read("summarizer_system.md")


def _no_tools_preamble() -> str:
    return render_prompt(_read("no_tools_preamble.md"), {"TOOL_LIST": ", ".join(COMPACT_FORBIDDEN_TOOLS)}) + "\n\n"


def get_compact_prompt(custom_instructions: str | None = None) -> str:
    prompt = _no_tools_preamble() + _read("base_compact_prompt.md") + "\n\n" + _read("tdd_compact_sections.md")
    if custom_instructions and custom_instructions.strip() != "":
        prompt += f"\n\nAdditional Instructions:\n{custom_instructions}"
    prompt += "\n\n" + _read("no_tools_trailer.md")
    return prompt


_ANALYSIS = re.compile(r"<analysis>[\s\S]*?</analysis>")
_SUMMARY = re.compile(r"<summary>([\s\S]*?)</summary>")
_BLANK_RUNS = re.compile(r"\n\n+")


def format_compact_summary(summary: str) -> str:
    formatted = _ANALYSIS.sub("", summary, count=1)
    match = _SUMMARY.search(formatted)
    if match:
        content = match.group(1) or ""
        formatted = _SUMMARY.sub(lambda _: f"Summary:\n{content.strip()}", formatted, count=1)
    formatted = _BLANK_RUNS.sub("\n\n", formatted)
    return formatted.strip()


def get_compact_user_summary_message(
    summary: str,
    suppress_follow_up_questions: bool = False,
    transcript_path: str | None = None,
    recent_messages_preserved: bool = False,
) -> str:
    base = f"{_read('summary_intro.md')}\n\n{format_compact_summary(summary)}"
    if transcript_path:
        base += "\n\n" + render_prompt(_read("summary_transcript_note.md"), {"TRANSCRIPT_PATH": transcript_path})
    if recent_messages_preserved:
        base += "\n\n" + _read("summary_recent_preserved.md")
    if suppress_follow_up_questions:
        return f"{base}\n{_read('summary_continuation.md')}"
    return base


__all__ = [
    "COMPACT_FORBIDDEN_TOOLS",
    "COMPACT_SUMMARIZER_SYSTEM_PROMPT",
    "format_compact_summary",
    "get_compact_prompt",
    "get_compact_user_summary_message",
]
