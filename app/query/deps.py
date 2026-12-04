from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, TypeAlias

from app.query.config import RunConfig
from app.query.state import CompactionResult, CompactionTracking, LoopState
from app.query.stop_hooks import StopHooks, build_stop_hooks_runner
from app.services.api.claude import stream_call_model
from app.services.compact.auto_compact import AutoCompactOutcome, auto_compact_if_needed
from app.services.compact.compact import (
    build_post_compact_messages,
    compact_conversation,
)
from app.services.compact.micro_compact import microcompact_messages
from app.services.compact.summarizer import (
    build_compact_summarizer,
    build_forked_compact_summarizer,
)
from app.services.tools.tool_orchestration import run_tools
from app.tdd.tdd_state_attachment import create_tdd_state_attachment_message
from app.utils.messages import Message, ToolCall

CallModel: TypeAlias = Callable[["LoopState", RunConfig], AsyncIterator[Message]]

RunTools: TypeAlias = Callable[
    [tuple[ToolCall, ...], tuple[Message, ...], "LoopState", RunConfig],
    AsyncIterator[Message],
]


Compact: TypeAlias = Callable[["LoopState", RunConfig], Awaitable[CompactionResult]]

UuidGenerator: TypeAlias = Callable[[], str]

NowProvider: TypeAlias = Callable[[], float]

EventSink: TypeAlias = Callable[[Any], None]

Microcompact: TypeAlias = Callable[[tuple[Message, ...], "LoopState", RunConfig], Awaitable[tuple[Message, ...]]]

Autocompact: TypeAlias = Callable[[tuple[Message, ...], "LoopState", RunConfig], Awaitable[Any]]


async def no_microcompact(messages: tuple[Message, ...], state: LoopState, config: RunConfig) -> tuple[Message, ...]:
    return messages


def query_haiku_for(context: Any) -> Callable[[str, str], Awaitable[str]]:
    from app.services.api.claude import query_haiku_for as production

    query: Callable[[str, str], Awaitable[str]] = production(context)
    return query


async def no_autocompact(messages: tuple[Message, ...], state: LoopState, config: RunConfig) -> Any:
    from app.services.compact.auto_compact import AutoCompactOutcome

    return AutoCompactOutcome(was_compacted=False)


@dataclass(frozen=True, slots=True)
class LoopDeps:
    call_model: CallModel
    run_tools: RunTools
    compact: Compact
    stop_hooks: StopHooks
    uuid: UuidGenerator
    now: NowProvider
    emit_event: EventSink
    microcompact: Microcompact = no_microcompact
    autocompact: Autocompact = no_autocompact
    query_haiku: Callable[[Any], Callable[[str, str], Awaitable[str]]] = lambda context: query_haiku_for(context)


def production_uuid() -> str:
    return str(uuid.uuid4())


def production_now() -> float:
    return time.time()


def production_emit_event(event: Any) -> None:
    pass


def query_source_of(context: Any) -> str:
    agent_type = getattr(context, "agent_type", None)
    return f"agent:{agent_type}" if getattr(context, "agent_id", None) else "sdk"


def post_compact_attachments(context: Any) -> list[Message]:
    app_state = context.get_app_state()
    return [
        create_tdd_state_attachment_message(
            app_state.phase_ledger, app_state.last_test_run, after_compaction=True, plan=app_state.tdd_plan
        )
    ]


async def production_microcompact(
    messages: tuple[Message, ...], state: LoopState, config: RunConfig
) -> tuple[Message, ...]:
    is_main_thread = getattr(state.tool_context, "agent_id", None) is None
    return tuple(microcompact_messages(messages, is_main_thread=is_main_thread).messages)


async def production_autocompact(
    messages: tuple[Message, ...], state: LoopState, config: RunConfig
) -> AutoCompactOutcome:
    return await auto_compact_if_needed(
        messages,
        state.tool_context,
        model=config.model,
        tracking=state.compaction_tracking,
        summarizer=build_compact_summarizer(),
        post_compact_attachments=post_compact_attachments,
        query_source=query_source_of(state.tool_context),
        transcript_path=state.tool_context.transcript_path,
        fork_summarizer=build_forked_compact_summarizer(state, config),
    )


async def production_compact(state: LoopState, config: RunConfig) -> CompactionResult:
    try:
        result = await compact_conversation(
            state.messages,
            state.tool_context,
            summarizer=build_compact_summarizer(),
            trigger="auto",
            post_compact_attachments=post_compact_attachments,
            model=config.model,
            transcript_path=state.tool_context.transcript_path,
            fork_summarizer=build_forked_compact_summarizer(state, config),
        )
    except Exception:
        return CompactionResult(compacted=False, messages=state.messages, tracking=state.compaction_tracking)
    messages: Sequence[Message] = build_post_compact_messages(result)
    tracking = CompactionTracking(compacted=True, turn_id=production_uuid(), turn_counter=0, consecutive_failures=0)
    return CompactionResult(compacted=True, messages=tuple(messages), tracking=tracking)


def get_production_deps() -> LoopDeps:
    return LoopDeps(
        call_model=stream_call_model,
        run_tools=run_tools,
        compact=production_compact,
        stop_hooks=build_stop_hooks_runner(),
        uuid=production_uuid,
        now=production_now,
        emit_event=production_emit_event,
        microcompact=production_microcompact,
        autocompact=production_autocompact,
    )
