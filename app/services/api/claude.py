from __future__ import annotations

import asyncio
import logging
import os
import uuid
from collections.abc import (
    AsyncIterable,
    AsyncIterator,
    Awaitable,
    Callable,
    Iterator,
    Sequence,
)
from typing import Any, cast

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    message_chunk_to_message,
)
from langchain_core.messages.tool import ToolCall, ToolCallChunk

from app.config.config import Config
from app.constants.system_prompt_sections import (
    resolve_system_prompt_sections,
)
from app.context import (
    append_system_context,
    get_session_context,
    get_system_prompt,
    prepend_user_context,
)
from app.query.config import RunConfig
from app.query.state import LoopState
from app.services.api.errors import (
    API_ERROR_MESSAGE_PREFIX,
    get_assistant_message_from_error,
    unwrap_error,
)
from app.services.api.with_retry import (
    FallbackTriggeredError,
    RetryContext,
    RetryOptions,
    with_retry,
)
from app.services.compact.compact import is_compact_boundary_message
from app.tool import Tool
from app.utils.chat_model_factory import get_chat_model
from app.utils.json import safe_parse_json
from app.utils.messages import (
    Message,
    create_assistant_api_error_message,
    ensure_tool_result_pairing,
    move_tool_result_media_to_user,
    normalize_messages_for_api,
)
from app.utils.model.model import provider_for_model
from app.utils.token_metrics import GlobalTokenTracker
from app.utils.tokens import get_max_output_tokens_for_model

logger = logging.getLogger(__name__)


def convert_tool_to_langchain(tool: Tool) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.prompt,
            "parameters": tool.input_schema,
        },
    }


def request_system_context(state: LoopState, config: RunConfig) -> dict[str, str]:
    ctx = state.tool_context
    context = dict(get_session_context(config.run_id, ctx.workspace).system_context)
    if ctx.omit_git_status:
        context.pop("gitStatus", None)
    return context


def request_user_context(state: LoopState, config: RunConfig) -> dict[str, str]:
    ctx = state.tool_context
    context = dict(get_session_context(config.run_id, ctx.workspace).user_context)
    if ctx.omit_claude_md:
        context.pop("claudeMd", None)
    context.update(ctx.extra_user_context or {})
    return context


def request_system_texts(state: LoopState, config: RunConfig) -> list[str]:
    from app.context import tdd_contract_section
    from app.utils.system_prompt import build_effective_system_prompt

    ctx = state.tool_context
    custom = getattr(ctx, "custom_system_prompt", None)
    default: list[str] = []
    if ctx.agent_system_prompt is None and not custom:
        default = resolve_default_system_prompt(ctx, config.run_id, ctx.tools)
    sections = build_effective_system_prompt(
        agent_system_prompt=ctx.agent_system_prompt, custom_system_prompt=custom, default_system_prompt=default,
        append_system_prompt=getattr(ctx, "append_system_prompt", None),
        tdd_contract=tdd_contract_section() if custom else None)
    return append_system_context(sections, request_system_context(state, config))


def resolve_default_system_prompt(ctx: Any, run_id: str, tools: Sequence[Tool]) -> list[str]:
    session = get_session_context(run_id, ctx.workspace)
    registry = ctx.skill_registry
    return resolve_system_prompt_sections(
        get_system_prompt(ctx.workspace, Config.MODEL, ctx.mcp_clients,
                          enabled_tools=frozenset(tool.name for tool in tools),
                          has_skills=bool(registry is not None and registry.get_skill_tool_commands())),
        session.section_cache)


def build_request_messages(state: LoopState, config: RunConfig) -> list[Message]:
    system = SystemMessage(content="\n\n".join(request_system_texts(state, config)))
    from app.utils.messages import is_signal_attachment_message

    sendable = [m for m in state.messages if not is_compact_boundary_message(m) and not is_signal_attachment_message(m)]
    history = prepend_user_context(
        ensure_tool_result_pairing(normalize_messages_for_api(sendable)), request_user_context(state, config))
    return [system, *history]


_global_token_tracker = GlobalTokenTracker()


def get_global_token_tracker() -> GlobalTokenTracker:
    return _global_token_tracker


def open_model_stream(state: LoopState, config: RunConfig, context: RetryContext) -> AsyncIterable[Any]:
    provider = provider_for_model(context.model, default=Config.CHAT_PROVIDER)
    request = build_request_messages(state, config)
    if provider != "anthropic":
        request = move_tool_result_media_to_user(request)
    messages_to_send, cache_kwargs = prepare_cached_request(
        request,
        provider=provider,
        system_texts=request_system_texts(state, config),
    )
    lc_tools = [convert_tool_to_langchain(t) for t in state.tool_context.tools]

    overrides: dict[str, Any] = {"max_tokens": context.max_tokens_override} if context.max_tokens_override else {}
    from app.utils.thinking import thinking_request_kwargs

    max_output = context.max_tokens_override or get_max_output_tokens_for_model(context.model)
    thinking, without_temperature = thinking_request_kwargs(
        provider, context.model, getattr(state.tool_context, "thinking_config", None), max_output)
    overrides.update(thinking)
    if not without_temperature:
        overrides["temperature"] = Config.TEMPERATURE
    model = get_chat_model(provider, model=context.model, **overrides)
    if lc_tools:
        model = model.bind_tools(lc_tools)

    callbacks: list[Any] = [_global_token_tracker]
    cost_tracker = state.tool_context.cost_tracker
    if cost_tracker is not None:
        callbacks.append(cost_tracker)
    try:
        stream: AsyncIterable[Any] = model.astream(
            messages_to_send, config={"callbacks": callbacks}, **cache_kwargs
        )
    except TypeError:
        stream = model.astream(messages_to_send, **cache_kwargs)
    return stream


async def stream_call_model(state: LoopState, config: RunConfig) -> AsyncIterator[Message]:
    sent_max_tokens: list[int] = []

    async def operation(attempt: int, context: RetryContext) -> AsyncIterable[Any]:
        sent_max_tokens[:] = [context.max_tokens_override or get_max_output_tokens_for_model(context.model)]
        stream = stop_on_cancel(open_model_stream(state, config, context), state.tool_context.cancel)
        iterator = stream.__aiter__()
        try:
            first = await iterator.__anext__()
        except StopAsyncIteration:
            return _empty_stream()
        return _restream(first, iterator)

    model = state.tool_context.main_loop_model or config.model
    try:
        opened = await with_retry(operation, _retry_options(state, config, model))
    except FallbackTriggeredError:
        raise
    except Exception as failure:
        if state.tool_context.cancel.cancelled:
            return
        error, error_model = unwrap_error(failure, model)
        logger.error("API request failed on %s: %s: %s", error_model, type(error).__name__, error, exc_info=error)
        yield get_assistant_message_from_error(error, error_model)
        return

    stop_reasons: list[str] = []

    async def watched() -> AsyncIterator[Any]:
        async for item in opened:
            reason = stop_reason_of(item)
            if reason is not None:
                stop_reasons.append(reason)
            yield item

    async for message in frame_content_blocks(watched(), getattr(state.tool_context, "on_stream_chunk", None)):
        yield message
    limit = sent_max_tokens[-1] if sent_max_tokens else get_max_output_tokens_for_model(model)
    cut_off = max_output_tokens_error(stop_reasons[-1] if stop_reasons else None, limit)
    if cut_off is not None:
        yield cut_off


def stop_reason_of(item: Any) -> str | None:
    metadata = getattr(item, "response_metadata", None)
    if not isinstance(metadata, dict):
        return None
    reason = metadata.get("stop_reason") or metadata.get("finish_reason")
    return reason if isinstance(reason, str) else None


MAX_TOKENS_STOP_REASONS = frozenset({"max_tokens", "length"})


def max_output_tokens_error(stop_reason: str | None, max_output_tokens: int) -> AIMessage | None:
    if stop_reason in MAX_TOKENS_STOP_REASONS:
        logger.info("Max output tokens reached: %d", max_output_tokens)
        content = (f"{API_ERROR_MESSAGE_PREFIX}: Claude's response exceeded the {max_output_tokens} output token "
                   "maximum. To configure this behavior, set the TDDAGENTS_MAX_OUTPUT_TOKENS environment variable.")
    elif stop_reason == "model_context_window_exceeded":
        logger.info("Context window exceeded (max output tokens %d)", max_output_tokens)
        content = f"{API_ERROR_MESSAGE_PREFIX}: The model has reached its context window limit."
    else:
        return None
    return create_assistant_api_error_message(content, error="max_output_tokens")


def _retry_options(state: LoopState, config: RunConfig, model: str) -> RetryOptions:
    return RetryOptions(
        model=model,
        max_retries=config.max_retries,
        fallback_model=config.fallback_model,
        on_notice=lambda notice: logger.warning(
            "Model call attempt %d/%d failed: %s",
            notice.attempt, notice.max_retries + 1, notice.error,
        ),
        is_cancelled=lambda: state.tool_context.cancel.cancelled,
    )


def stop_on_cancel(stream: AsyncIterable[Any], cancel: Any) -> AsyncIterator[Any]:
    async def items() -> AsyncIterator[Any]:
        iterator = stream.__aiter__()
        fired = asyncio.Event()
        remove = cancel.add_listener(fired.set) if cancel is not None else (lambda: None)
        aborted = asyncio.ensure_future(fired.wait())
        try:
            while cancel is None or not cancel.cancelled:
                nxt: asyncio.Future[Any] = asyncio.ensure_future(iterator.__anext__())
                await asyncio.wait({nxt, aborted}, return_when=asyncio.FIRST_COMPLETED)
                if not nxt.done():
                    nxt.cancel()
                    await asyncio.gather(nxt, return_exceptions=True)
                    return
                try:
                    item = nxt.result()
                except StopAsyncIteration:
                    return
                yield item
        finally:
            remove()
            aborted.cancel()
            close = getattr(iterator, "aclose", None)
            if close is not None:
                try:
                    await close()
                except Exception:
                    logger.debug("Closing the aborted model stream failed", exc_info=True)

    return items()


async def _empty_stream() -> AsyncIterator[Any]:
    return
    yield


async def _restream(first: Any, rest: AsyncIterator[Any]) -> AsyncIterator[Any]:
    yield first
    async for item in rest:
        yield item


BlockKey = tuple[str, int]

TEXT_BLOCK: BlockKey = ("text", -1)


def _tool_call_chunks(chunk: AIMessageChunk) -> list[dict[str, Any]]:
    raw = getattr(chunk, "tool_call_chunks", None) or []
    return [c for c in raw if isinstance(c, dict)]


def _has_text(chunk: AIMessageChunk) -> bool:
    content = chunk.content
    if isinstance(content, str):
        return bool(content)
    return bool(content)


def split_chunk_into_blocks(chunk: AIMessageChunk) -> list[tuple[BlockKey, AIMessageChunk]]:
    calls = _tool_call_chunks(chunk)
    if not calls:
        return [(TEXT_BLOCK, chunk)]

    parts: list[tuple[BlockKey, AIMessageChunk]] = []
    content = chunk.content
    if isinstance(content, list):
        tool_indexes = {call.get("index") for call in calls}
        content = [e for e in content if not (isinstance(e, dict) and e.get("index") in tool_indexes)]
    if content:
        parts.append((TEXT_BLOCK, AIMessageChunk(content=content)))

    by_index: dict[int, list[dict[str, Any]]] = {}
    for call in calls:
        index = call.get("index")
        by_index.setdefault(index if isinstance(index, int) else 0, []).append(call)

    for index, grouped in by_index.items():
        chunks = cast("list[ToolCallChunk]", grouped)
        parts.append((("tool", index), AIMessageChunk(content="", tool_call_chunks=chunks)))
    return parts


def _is_empty(chunk: AIMessageChunk) -> bool:
    return not _has_text(chunk) and not _tool_call_chunks(chunk)


class BlockAccumulator:
    def __init__(self) -> None:
        self._key: BlockKey | None = None
        self._chunk: AIMessageChunk | None = None

    def add(self, chunk: AIMessageChunk) -> Iterator[BaseMessage]:
        if _is_empty(chunk):
            if self._chunk is not None:
                empty: str | list[Any] = [] if isinstance(self._chunk.content, list) else ""
                self._chunk = self._chunk + chunk.model_copy(update={"content": empty})
            return

        for key, part in split_chunk_into_blocks(chunk):
            if self._key is not None and key != self._key:
                yield from self.flush()
            if self._chunk is None:
                self._key, self._chunk = key, part
            else:
                self._chunk = self._chunk + part

    def flush(self) -> Iterator[BaseMessage]:
        if self._chunk is not None:
            yield parse_tool_inputs_strictly(self._chunk, message_chunk_to_message(self._chunk))
        self._key, self._chunk = None, None


def parse_tool_inputs_strictly(chunk: AIMessageChunk, message: BaseMessage) -> BaseMessage:
    raw = [c for c in _tool_call_chunks(chunk) if c.get("name")]
    if not raw or not isinstance(message, AIMessage):
        return message
    calls: list[ToolCall] = []
    for entry in raw:
        name = str(entry["name"])
        text = entry.get("args") or ""
        parsed = safe_parse_json(text, should_log_error=False) if isinstance(text, str) else None
        if parsed is None and text:
            logger.warning("tool input JSON parse fail: %s (%d chars): %s", name, len(text), str(text)[:200])
        calls.append(ToolCall(name=name, args=parsed if isinstance(parsed, dict) else {}, id=entry.get("id"),
                              type="tool_call"))
    invalid = [c for c in message.invalid_tool_calls if not c.get("name")]
    return message.model_copy(update={"tool_calls": calls, "invalid_tool_calls": invalid})


async def frame_content_blocks(
    stream: AsyncIterable[Any], on_chunk: Callable[[AIMessageChunk | None], None] | None = None
) -> AsyncIterator[BaseMessage]:
    accumulator = BlockAccumulator()
    response_id = f"msg_{uuid.uuid4().hex}"

    def stamped(message: BaseMessage) -> BaseMessage:
        return message.model_copy(update={"id": response_id}) if isinstance(message, AIMessage) else message

    async for item in stream:
        if isinstance(item, AIMessageChunk):
            if on_chunk is not None:
                on_chunk(item)
            for message in accumulator.add(item):
                yield stamped(message)
            continue
        if isinstance(item, BaseMessage):
            for message in accumulator.flush():
                yield stamped(message)
            yield item
    if on_chunk is not None:
        on_chunk(None)
    for message in accumulator.flush():
        yield stamped(message)


EPHEMERAL_CACHE_CONTROL: dict[str, str] = {"type": "ephemeral"}


def get_prompt_caching_enabled() -> bool:
    value = os.environ.get("TDDAGENTS_DISABLE_PROMPT_CACHING")
    return not (value is not None and value.strip().lower() in ("1", "true", "yes", "on"))


def system_prompt_blocks_for_api(system_texts: Sequence[str], *, enable_caching: bool) -> list[dict[str, Any]]:
    joined = "\n\n".join(text for text in system_texts if text)
    if not joined:
        return []
    block: dict[str, Any] = {"type": "text", "text": joined}
    if enable_caching:
        block["cache_control"] = dict(EPHEMERAL_CACHE_CONTROL)
    return [block]


def prepare_cached_request(
    messages: Sequence[Any], *, provider: str, system_texts: Sequence[str]
) -> tuple[list[Any], dict[str, Any]]:
    if provider != "anthropic" or not get_prompt_caching_enabled():
        return list(messages), {}
    from langchain_core.messages import SystemMessage

    blocks = system_prompt_blocks_for_api(system_texts, enable_caching=True)
    content: list[str | dict[Any, Any]] = list(blocks)
    prepared = [SystemMessage(content=content), *messages[1:]] if blocks else list(messages)
    return prepared, {"cache_control": dict(EPHEMERAL_CACHE_CONTROL)}


def query_haiku_for(context: Any) -> Callable[[str, str], Awaitable[str]]:
    from app.config.config import Config
    from app.utils.hooks.exec_prompt_hook import (
        build_prompt_model_caller,
        get_small_fast_model,
    )
    from app.utils.model.model import provider_for_model

    model = get_small_fast_model(str(getattr(context, "main_loop_model", None) or Config.MODEL))
    caller = build_prompt_model_caller(provider_for_model(model, default=Config.CHAT_PROVIDER))

    async def query(system_prompt: str, user_prompt: str) -> str:
        return await caller([HumanMessage(content=user_prompt)], system_prompt, model, {})

    return query


__all__ = [
    "TEXT_BLOCK",
    "BlockAccumulator",
    "BlockKey",
    "frame_content_blocks",
    "query_haiku_for",
    "split_chunk_into_blocks",
    "stop_on_cancel",
]
