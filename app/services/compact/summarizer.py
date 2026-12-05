from __future__ import annotations

import dataclasses
import re
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, SystemMessage

from app.config.config import Config
from app.query.config import RunConfig
from app.query.state import LoopState
from app.services.api.claude import stream_call_model
from app.services.compact.compact import (
    PROMPT_TOO_LONG_ERROR_MESSAGE,
    CompactSummarizer,
    ForkCompactSummarizer,
)
from app.services.compact.prompt import COMPACT_SUMMARIZER_SYSTEM_PROMPT
from app.utils.chat_model_factory import get_chat_model
from app.utils.messages import Message

_CONTEXT_OVERFLOW = re.compile(
    r"prompt is too long|maximum context length|context_length_exceeded|context length", re.IGNORECASE
)


def is_context_overflow_error(exc: BaseException) -> bool:
    return _CONTEXT_OVERFLOW.search(str(exc)) is not None


def build_compact_summarizer(provider: str | None = None, model: str | None = None) -> CompactSummarizer:
    async def summarize(
        messages: Sequence[Message], summary_request: Message, context: Any, *, max_output_tokens: int
    ) -> Message:
        chat = get_chat_model(
            provider or Config.CHAT_PROVIDER,
            model=model or Config.MODEL,
            temperature=Config.TEMPERATURE,
            max_tokens=max_output_tokens,
        )
        request = [
            SystemMessage(content=COMPACT_SUMMARIZER_SYSTEM_PROMPT),
            *(m for m in messages if getattr(m, "type", None) != "system"),
            summary_request,
        ]
        try:
            reply: Message = await chat.ainvoke(request)
        except Exception as exc:
            if not is_context_overflow_error(exc):
                raise
            details = str(exc)
            return AIMessage(
                content=f"{PROMPT_TOO_LONG_ERROR_MESSAGE}: {details}",
                additional_kwargs={"is_api_error_message": True, "api_error": "prompt_too_long",
                                   "error_details": details},
            )
        return reply

    return summarize


def build_forked_compact_summarizer(state: LoopState, config: RunConfig) -> ForkCompactSummarizer:
    async def fork(messages: Sequence[Message], summary_request: Message, context: Any) -> Message:
        fork_state = dataclasses.replace(state, messages=(*messages, summary_request))
        texts = [
            block.get("text", "") if isinstance(block, dict) else str(block)
            async for reply in stream_call_model(fork_state, config)
            if isinstance(reply, AIMessage)
            for block in (reply.content if isinstance(reply.content, list) else [reply.content])
            if not isinstance(block, dict) or block.get("type") == "text"
        ]
        return AIMessage(content="".join(texts))

    return fork


__all__ = ["build_compact_summarizer", "build_forked_compact_summarizer", "is_context_overflow_error"]
