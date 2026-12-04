from __future__ import annotations

from typing import TYPE_CHECKING, Any

from langchain_core.messages import HumanMessage

from app.query.stop_hooks import StopHookResult
from app.tdd.plan import PlanItem, TddPlan, render_plan, update_tdd_plan

if TYPE_CHECKING:
    from app.query.state import LoopState


def next_item_message(done: PlanItem, plan: TddPlan) -> str:
    current = plan.current
    assert current is not None
    return (
        f"Sub-requirement {done.id} is done: RunTests observed its tests written, passing, and passing again "
        "after REFACTOR.\n\n"
        f"Next sub-requirement ({plan.done_count + 1} of {len(plan.items)}): {current.id}. {current.text}\n\n"
        "The TDD ledger is back in RED for it: write robust tests for this sub-requirement, covering every "
        "relevant scenario and edge case, and run RunTests before implementing it.\n\n"
        f"Plan:\n{render_plan(plan)}"
    )


def advance_between_tools(context: Any) -> HumanMessage | None:
    app_state = context.get_app_state()
    plan = app_state.tdd_plan
    done = plan.current
    if done is None or not app_state.phase_ledger.is_cycle_complete:
        return None
    ledger = app_state.phase_ledger
    plan = update_tdd_plan(context, lambda p: p.complete_current(ledger))
    if plan.is_complete or app_state.tdd_paused:
        return None
    return HumanMessage(content=next_item_message(done, plan), additional_kwargs={"is_meta": True})


def advance_plan(state: LoopState) -> StopHookResult | None:
    context: Any = state.tool_context
    app_state = context.get_app_state()
    plan = app_state.tdd_plan
    if not plan.items:
        return None
    ledger = app_state.phase_ledger
    done = plan.current
    if done is not None and ledger.is_cycle_complete:
        plan = update_tdd_plan(context, lambda p: p.complete_current(ledger))
        if plan.is_complete:
            return StopHookResult()
        if app_state.tdd_paused:
            return StopHookResult(prevent_continuation=True)
        return StopHookResult(blocking_errors=(HumanMessage(content=next_item_message(done, plan)),))
    if plan.is_complete:
        return StopHookResult()
    if app_state.tdd_paused:
        return StopHookResult(prevent_continuation=True)
    return None
