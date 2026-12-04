from __future__ import annotations

from collections.abc import Awaitable
from dataclasses import dataclass

from app.query.transitions import Transition
from app.tdd.ledger import PhaseLedger
from app.tool import ToolContext
from app.utils.messages import Message, ToolUseSummaryMessage


@dataclass(frozen=True, slots=True)
class CompactionTracking:
    compacted: bool
    turn_id: str
    turn_counter: int
    consecutive_failures: int | None = None


@dataclass(frozen=True, slots=True)
class CompactionResult:
    compacted: bool
    messages: tuple[Message, ...]
    tracking: CompactionTracking | None = None


@dataclass(frozen=True, slots=True)
class LoopState:
    messages: tuple[Message, ...]
    tool_context: ToolContext
    phase_ledger: PhaseLedger
    compaction_tracking: CompactionTracking | None
    has_attempted_reactive_compact: bool
    max_output_tokens_recovery_count: int
    stop_hook_active: bool | None
    turn_count: int
    transition: Transition | None
    pending_tool_use_summary: Awaitable[ToolUseSummaryMessage | None] | None


def initial_loop_state(
    messages: tuple[Message, ...],
    tool_context: ToolContext,
) -> LoopState:
    ledger = tool_context.get_app_state().phase_ledger

    return LoopState(
        messages=messages,
        tool_context=tool_context,
        phase_ledger=ledger,
        compaction_tracking=None,
        has_attempted_reactive_compact=False,
        max_output_tokens_recovery_count=0,
        stop_hook_active=None,
        turn_count=1,
        transition=None,
        pending_tool_use_summary=None,
    )
