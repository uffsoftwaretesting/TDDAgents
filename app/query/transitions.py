from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Continue(StrEnum):
    NEXT_TURN = "next_turn"

    STOP_HOOK_BLOCKING = "stop_hook_blocking"

    REACTIVE_COMPACT_RETRY = "reactive_compact_retry"

    MAX_OUTPUT_TOKENS_RECOVERY = "max_output_tokens_recovery"


class Terminal(StrEnum):
    COMPLETED = "completed"

    BLOCKING_LIMIT = "blocking_limit"

    MODEL_ERROR = "model_error"

    PROMPT_TOO_LONG = "prompt_too_long"

    ABORTED_STREAMING = "aborted_streaming"

    ABORTED_TOOLS = "aborted_tools"

    STOP_HOOK_PREVENTED = "stop_hook_prevented"

    HOOK_STOPPED = "hook_stopped"

    MAX_TURNS = "max_turns"


@dataclass(frozen=True, slots=True)
class Transition:
    reason: Continue
    attempt: int | None = None


@dataclass(frozen=True, slots=True)
class Terminated:
    reason: Terminal
