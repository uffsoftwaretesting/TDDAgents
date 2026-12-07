from __future__ import annotations

import os

from app.utils.tddagentsmd import is_env_truthy
from app.utils.ripgrep import is_env_defined_falsy

PLAN_V2_AGENT_COUNT_ENV = "TDDAGENTS_PLAN_V2_AGENT_COUNT"
PLAN_V2_EXPLORE_AGENT_COUNT_ENV = "TDDAGENTS_PLAN_V2_EXPLORE_AGENT_COUNT"
PLAN_MODE_INTERVIEW_PHASE_ENV = "TDDAGENTS_PLAN_MODE_INTERVIEW_PHASE"


def _count(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw:
        try:
            count = int(raw)
        except ValueError:
            return default
        if 0 < count <= 10:
            return count
    return default


def get_plan_mode_v2_agent_count() -> int:
    return _count(PLAN_V2_AGENT_COUNT_ENV, 1)


def get_plan_mode_v2_explore_agent_count() -> int:
    return _count(PLAN_V2_EXPLORE_AGENT_COUNT_ENV, 3)


def is_plan_mode_interview_phase_enabled() -> bool:
    value = os.environ.get(PLAN_MODE_INTERVIEW_PHASE_ENV)
    if is_env_truthy(value):
        return True
    if is_env_defined_falsy(value):
        return False
    return False


def get_pewter_ledger_variant() -> str | None:
    return None


__all__ = [
    "PLAN_MODE_INTERVIEW_PHASE_ENV",
    "PLAN_V2_AGENT_COUNT_ENV",
    "PLAN_V2_EXPLORE_AGENT_COUNT_ENV",
    "get_pewter_ledger_variant",
    "get_plan_mode_v2_agent_count",
    "get_plan_mode_v2_explore_agent_count",
    "is_plan_mode_interview_phase_enabled",
]
