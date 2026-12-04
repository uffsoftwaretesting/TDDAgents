from __future__ import annotations

from typing import TYPE_CHECKING

from app.tdd.ledger import PhaseLedger
from app.tools.agent_tool.load_agents_dir import AgentDefinition

if TYPE_CHECKING:
    from app.state.app_state_store import AppState


def refuse_background_phase_agent(agent: AgentDefinition, requested: bool) -> None:
    if agent.phase is not None and requested:
        raise ValueError(
            f"Agent '{agent.name}' declares TDD phase {agent.phase} and cannot run in the background: a "
            "background worker's state changes are discarded, so its RunTests could not move the phase "
            "ledger. Run it in the foreground."
        )


def phase_on_spawn(state: AppState, agent: AgentDefinition) -> PhaseLedger:
    ledger = state.phase_ledger
    if agent.phase is None or agent.phase == ledger.phase or state.tdd_plan.current is None:
        return ledger
    try:
        return ledger.transition_to(agent.phase)
    except ValueError as exc:
        raise ValueError(f"Agent '{agent.name}' cannot start: {exc}") from None
