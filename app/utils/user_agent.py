from __future__ import annotations

from app.constants.product import VERSION

USER_AGENT_PRODUCT = "tddagents"


def get_tddagents_user_agent() -> str:
    return f"{USER_AGENT_PRODUCT}/{VERSION}"


__all__ = ["USER_AGENT_PRODUCT", "get_tddagents_user_agent"]
