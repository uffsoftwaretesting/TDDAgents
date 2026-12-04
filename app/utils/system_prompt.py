from __future__ import annotations

from collections.abc import Sequence


def build_effective_system_prompt(
    *,
    agent_system_prompt: Sequence[str] | None,
    custom_system_prompt: str | None,
    default_system_prompt: Sequence[str],
    append_system_prompt: str | None,
    tdd_contract: str | None = None,
) -> list[str]:
    if agent_system_prompt is not None:
        base = list(agent_system_prompt)
    elif custom_system_prompt:
        base = [custom_system_prompt, *([tdd_contract] if tdd_contract else [])]
    else:
        base = list(default_system_prompt)
    return [*base, *([append_system_prompt] if append_system_prompt else [])]


__all__ = ["build_effective_system_prompt"]
