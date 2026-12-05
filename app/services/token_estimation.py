from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from langchain_core.messages import HumanMessage

from app.utils.messages import Message

logger = logging.getLogger(__name__)

TOOLS_ONLY_PLACEHOLDER = "foo"

ProviderCounter = Callable[[str, str, Sequence[Message], Sequence[Mapping[str, Any]]], Awaitable[int | None]]
TokenCounter = Callable[[Sequence[Message], Sequence[Mapping[str, Any]]], Awaitable[int | None]]


async def _provider_count(provider: str, model: str, messages: Sequence[Message],
                          tools: Sequence[Mapping[str, Any]]) -> int | None:
    from app.utils.chat_model_factory import count_input_tokens

    return await count_input_tokens(provider, model, messages, tools)


async def count_messages_tokens_with_api(
    messages: Sequence[Message], tools: Sequence[Mapping[str, Any]], *, model: str, provider: str | None = None,
    counter: ProviderCounter | None = None,
) -> int | None:
    from app.config.config import Config

    to_send: Sequence[Message] = messages if messages else [HumanMessage(content=TOOLS_ONLY_PLACEHOLDER)]
    try:
        count = await (counter or _provider_count)(provider or Config.CHAT_PROVIDER, model, to_send, tools)
    except Exception:
        logger.exception("countMessagesTokensWithAPI failed")
        return None
    return count if isinstance(count, int) else None


def api_token_counter(model: str, *, provider: str | None = None,
                      counter: ProviderCounter | None = None) -> TokenCounter:
    from app.utils.analyze_context import rough_count_tokens

    async def count(messages: Sequence[Message], tools: Sequence[Mapping[str, Any]]) -> int | None:
        counted = await count_messages_tokens_with_api(messages, tools, model=model, provider=provider,
                                                       counter=counter)
        return counted if counted is not None else await rough_count_tokens(messages, tools)

    return count


__all__ = [
    "TOOLS_ONLY_PLACEHOLDER",
    "api_token_counter",
    "count_messages_tokens_with_api",
]
