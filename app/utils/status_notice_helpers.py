from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.utils.tokens import rough_token_count_estimation

AGENT_DESCRIPTIONS_THRESHOLD = 15_000


def agent_description_tokens(agent: Any) -> int:
    return rough_token_count_estimation(f"{agent.name}: {agent.description}")


def get_agent_descriptions_total_tokens(active_agents: Iterable[Any] | None) -> int:
    if active_agents is None:
        return 0
    return sum(agent_description_tokens(agent) for agent in active_agents if agent.source != "built-in")


__all__ = ["AGENT_DESCRIPTIONS_THRESHOLD", "agent_description_tokens", "get_agent_descriptions_total_tokens"]
