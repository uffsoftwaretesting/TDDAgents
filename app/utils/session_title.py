from __future__ import annotations

import json
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

logger = logging.getLogger(__name__)

MAX_CONVERSATION_TEXT = 1000

SESSION_TITLE_PROMPT = """Generate a concise, sentence-case title (3-7 words) that captures the main topic or goal of this coding session. The title should be clear enough that the user recognizes the session in a list. Use sentence case: capitalize only the first word and proper nouns.

Return JSON with a single "title" field.

Good examples:
{"title": "Fix login button on mobile"}
{"title": "Add OAuth authentication"}
{"title": "Debug failing CI tests"}
{"title": "Refactor API client error handling"}

Bad (too vague): {"title": "Code changes"}
Bad (too long): {"title": "Investigate and fix the issue where the login button does not respond on mobile devices"}
Bad (wrong case): {"title": "Fix Login Button On Mobile"}"""

QueryHaiku = Callable[[str, str], Awaitable[str]]


def extract_conversation_text(messages: Sequence[Any]) -> str:
    parts: list[str] = []
    for message in messages:
        if getattr(message, "type", None) not in ("human", "ai"):
            continue
        if (getattr(message, "additional_kwargs", None) or {}).get("is_meta"):
            continue
        content = message.content
        if isinstance(content, str):
            parts.append(content)
        else:
            parts.extend(str(block.get("text", "")) for block in content
                         if isinstance(block, dict) and block.get("type") == "text" and "text" in block)
    text = "\n".join(parts)
    return text[-MAX_CONVERSATION_TEXT:] if len(text) > MAX_CONVERSATION_TEXT else text


def parse_title(text: str) -> str | None:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        data = json.loads(match.group(0) if match else text)
    except ValueError:
        return None
    title = data.get("title") if isinstance(data, dict) else None
    return title.strip() or None if isinstance(title, str) else None


async def generate_session_title(description: str, query_haiku: QueryHaiku) -> str | None:
    trimmed = description.strip()
    if not trimmed:
        return None
    try:
        return parse_title(await query_haiku(SESSION_TITLE_PROMPT, trimmed))
    except Exception as error:
        logger.error("generateSessionTitle failed: %s", error)
        return None


__all__ = [
    "MAX_CONVERSATION_TEXT",
    "SESSION_TITLE_PROMPT",
    "extract_conversation_text",
    "generate_session_title",
    "parse_title",
]
