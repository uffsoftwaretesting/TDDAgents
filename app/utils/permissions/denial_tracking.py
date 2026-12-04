from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True, slots=True)
class DenialTrackingState:
    consecutive_denials: int = 0
    total_denials: int = 0


MAX_CONSECUTIVE_DENIALS = 3
MAX_TOTAL_DENIALS = 20


def create_denial_tracking_state() -> DenialTrackingState:
    return DenialTrackingState()


def record_denial(state: DenialTrackingState) -> DenialTrackingState:
    return replace(
        state,
        consecutive_denials=state.consecutive_denials + 1,
        total_denials=state.total_denials + 1,
    )


def record_success(state: DenialTrackingState) -> DenialTrackingState:
    if state.consecutive_denials == 0:
        return state
    return replace(state, consecutive_denials=0)


def should_fallback_to_prompting(state: DenialTrackingState) -> bool:
    return state.consecutive_denials >= MAX_CONSECUTIVE_DENIALS or state.total_denials >= MAX_TOTAL_DENIALS


__all__ = [
    "MAX_CONSECUTIVE_DENIALS",
    "MAX_TOTAL_DENIALS",
    "DenialTrackingState",
    "create_denial_tracking_state",
    "record_denial",
    "record_success",
    "should_fallback_to_prompting",
]
