from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.utils.messages import Message

if TYPE_CHECKING:
    from app.query.config import RunConfig
    from app.query.state import LoopState


@dataclass(frozen=True, slots=True)
class WithholdGateSnapshot:
    reactive_compact_enabled: bool
    context_collapse_enabled: bool
    media_recovery_enabled: bool
    max_output_tokens_recovery_enabled: bool
    max_output_tokens_escalate_enabled: bool


def take_withhold_gate_snapshot(
    state: LoopState, config: RunConfig
) -> WithholdGateSnapshot:
    reactive_compact_ok = not state.has_attempted_reactive_compact

    max_tokens_ok = True

    return WithholdGateSnapshot(
        reactive_compact_enabled=reactive_compact_ok,
        context_collapse_enabled=False,
        media_recovery_enabled=False,
        max_output_tokens_recovery_enabled=max_tokens_ok,
        max_output_tokens_escalate_enabled=False,
    )


def _get_api_error(message: Message) -> str | None:
    api_err = getattr(message, "api_error", None)
    if isinstance(api_err, str):
        return api_err
    additional = getattr(message, "additional_kwargs", None)
    if isinstance(additional, dict):
        val = additional.get("api_error")
        if isinstance(val, str):
            return val
    return None


def is_prompt_too_long(message: Message) -> bool:
    err = _get_api_error(message)
    if err in ("prompt_too_long", "context_length_exceeded"):
        return True

    status_code: Any = getattr(message, "status_code", None)
    if status_code == 413:
        return True

    additional = getattr(message, "additional_kwargs", None)
    if isinstance(additional, dict) and additional.get("status_code") == 413:
        return True

    content = getattr(message, "content", None)
    return isinstance(content, str) and (
        "prompt is too long" in content.lower()
        or "maximum context length" in content.lower()
        or "exceeds token limit" in content.lower()
    )


def is_max_output_tokens(message: Message) -> bool:
    return _get_api_error(message) == "max_output_tokens"


def is_media_size_error(message: Message) -> bool:
    err = _get_api_error(message)
    if err in ("image_error", "media_size_error", "media_too_large"):
        return True

    content = getattr(message, "content", None)
    return isinstance(content, str) and "image exceeds" in content.lower()


def is_withheld_error(message: Message, gate: WithholdGateSnapshot) -> bool:
    if is_prompt_too_long(message):
        return gate.reactive_compact_enabled or gate.context_collapse_enabled

    if is_media_size_error(message):
        return gate.media_recovery_enabled

    if is_max_output_tokens(message):
        return (
            gate.max_output_tokens_recovery_enabled
            or gate.max_output_tokens_escalate_enabled
        )

    return False
