from __future__ import annotations

from pathlib import Path
from typing import Literal

PROMPTS_DIR = Path(__file__).with_name("prompts")

MEMORY_TYPES: tuple[str, ...] = ("user", "feedback", "project", "reference")

MemoryType = Literal["user", "feedback", "project", "reference"]


def parse_memory_type(raw: object) -> str | None:
    return raw if isinstance(raw, str) and raw in MEMORY_TYPES else None


def _section(name: str) -> tuple[str, ...]:
    text = (PROMPTS_DIR / name).read_text(encoding="utf-8")
    return tuple(text.removesuffix("\n").split("\n"))


TYPES_SECTION_COMBINED = _section("types_section_combined.md")
TYPES_SECTION_INDIVIDUAL = _section("types_section_individual.md")
WHAT_NOT_TO_SAVE_SECTION = _section("what_not_to_save_section.md")
MEMORY_DRIFT_CAVEAT = _section("memory_drift_caveat.md")[0]
WHEN_TO_ACCESS_SECTION = (*_section("when_to_access_section.md"), MEMORY_DRIFT_CAVEAT)
TRUSTING_RECALL_SECTION = _section("trusting_recall_section.md")

MEMORY_FRONTMATTER_EXAMPLE: tuple[str, ...] = (
    "```markdown",
    "---",
    "name: {{memory name}}",
    "description: {{one-line description — used to decide relevance in future conversations, so be specific}}",
    f"type: {{{{{', '.join(MEMORY_TYPES)}}}}}",
    "---",
    "",
    ("{{memory content — for feedback/project types, structure as: rule/fact, then **Why:** and **How to apply:** "
     "lines}}"),
    "```",
)
