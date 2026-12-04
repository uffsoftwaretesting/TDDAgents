from __future__ import annotations

import dataclasses
import re
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

BTW_PATTERN = re.compile(r"^/btw\b", re.IGNORECASE)

SIDE_QUESTION_WRAPPER = """<system-reminder>This is a side question from the user. You must answer this question directly in a single response.

IMPORTANT CONTEXT:
- You are a separate, lightweight agent spawned to answer this one question
- The main agent is NOT interrupted - it continues working independently in the background
- You share the conversation context but are a completely separate instance
- Do NOT reference being interrupted or what you were "previously doing" - that framing is incorrect

CRITICAL CONSTRAINTS:
- You have NO tools available - you cannot read files, run commands, search, or take any actions
- This is a one-off response - there will be no follow-up turns
- You can ONLY provide information based on what you already know from the conversation context
- NEVER say things like "Let me try...", "I'll now...", "Let me check...", or promise to take any action
- If you don't know the answer, say so - do not offer to look it up or investigate

Simply answer the question with the information you have.</system-reminder>

"""

CallModel = Callable[[Any, Any], AsyncIterator[Any]]


def find_btw_trigger_positions(text: str) -> list[dict[str, Any]]:
    return [{"word": m.group(0), "start": m.start(), "end": m.end()} for m in BTW_PATTERN.finditer(text)]


def wrap_side_question(question: str) -> str:
    return f"{SIDE_QUESTION_WRAPPER}{question}"


def extract_side_question_response(messages: Sequence[Any]) -> str | None:
    replies = [m for m in messages if isinstance(m, AIMessage)]
    api_error = next((m for m in replies if m.additional_kwargs.get("is_api_error_message")), None)
    answers = [m for m in replies if m is not api_error]
    if answers:
        texts = []
        for reply in answers:
            content = reply.content
            texts.extend([content] if isinstance(content, str) else [
                str(b.get("text", "")) for b in content if isinstance(b, dict) and b.get("type") == "text"])
        text = "\n\n".join(t for t in texts if t).strip()
        if text:
            return text
        call = next((c for m in answers for c in m.tool_calls), None)
        if call is not None:
            return (f"(The model tried to call {call.get('name') or 'a tool'} instead of answering directly. "
                    "Try rephrasing or ask in the main conversation.)")
    if api_error is not None:
        content = api_error.content if isinstance(api_error.content, str) else str(api_error.content)
        return f"(API error: {content})"
    return None


async def run_side_question(question: str, state: Any, config: Any, call_model: CallModel) -> str | None:
    fork = dataclasses.replace(state, messages=(*state.messages, HumanMessage(content=wrap_side_question(question))))
    return extract_side_question_response([message async for message in call_model(fork, config)])


__all__ = [
    "BTW_PATTERN",
    "SIDE_QUESTION_WRAPPER",
    "extract_side_question_response",
    "find_btw_trigger_positions",
    "run_side_question",
    "wrap_side_question",
]
