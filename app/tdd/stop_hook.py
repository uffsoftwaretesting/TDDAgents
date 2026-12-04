from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from langchain_core.messages import AIMessage, HumanMessage

from app.query.stop_hooks import StopHookResult
from app.tdd.coverage_gate import COVERAGE_RULE_OF_THUMB
from app.tdd.ledger import PhaseLedger, TddPhase
from app.tdd.phase_permissions import BACK_TO_RED, NO_PROJECT_CONFIG
from app.tdd.project_config import invalid_project_config_note
from app.tdd.tdd_plan_tool.tdd_plan_tool import UPDATE_PLAN_TOOL_NAME
from app.tools.ask_user_question_tool.ask_user_question_tool import (
    ASK_USER_QUESTION_TOOL_NAME,
)
from app.types.hooks import get_stop_hook_message
from app.utils.debug import log_for_debugging
from app.utils.messages import HookBlockingError

if TYPE_CHECKING:
    from app.query.config import RunConfig
    from app.query.state import LoopState


ASK_THE_USER = ("Escalate to the user with AskUserQuestion only when you're genuinely stuck after investigation, "
                "not as a first response to friction.")
PLAIN_TEXT_QUESTION = ("A question asked in plain text gets no answer while the cycle is incomplete: the turn "
                       "goes on.")
TDD_STOP_HOOK_COMMAND = "tdd_phase_incomplete_hook"

RED_WAYS_FORWARD = ("Write or extend the tests for this sub-requirement, covering every relevant scenario and edge "
                    "case, then run RunTests.")
RED_DUPLICATE_WAY = ("If an earlier sub-requirement already built and tested this one's behaviour, you may instead "
                     "propose an UpdatePlan change that merges or rewords it; the user approves it.")


def _red_fact(state: LoopState) -> str:
    from app.tdd.suite_fingerprint import context_test_fingerprint, have_tests_changed

    app_state = state.tool_context.get_app_state()
    current = context_test_fingerprint(state.tool_context)
    if current is None:
        return "they could not be read"
    if not have_tests_changed(current, app_state.tdd_item_test_baseline):
        return "they have not changed since this sub-requirement started"
    return "they changed, and no RunTests run has counted since"


def _last_run_fact(state: LoopState, phase: TddPhase) -> str:
    run = state.tool_context.get_app_state().last_test_run
    if run is None or run.phase != phase:
        return f"no RunTests run since {phase.value} started"
    return f"the last RunTests run in {phase.value} exited {run.exit_code} ({run.meaning}) and did not meet it"


def _open_phase(ledger: PhaseLedger) -> TddPhase:
    if not ledger.tests_written:
        return TddPhase.RED
    return TddPhase.GREEN if not ledger.green_passed else TddPhase.REFACTOR


def _fails_closed(state: LoopState) -> bool:
    app_state = state.tool_context.get_app_state()
    return app_state.project_config is None and app_state.tdd_plan.current is not None


def incomplete_cycle_message(ledger: PhaseLedger, state: LoopState) -> str:
    from app.tdd.run_tests_tool.run_tests_tool import PHASE_RULES

    phase = _open_phase(ledger)
    if _fails_closed(state):
        note = invalid_project_config_note(state.tool_context.get_app_state().project_config_issues)
        return f"TDD cycle incomplete: {phase.value}. {PHASE_RULES[phase]}: {NO_PROJECT_CONFIG}{note}"
    tools = {getattr(tool, "name", None) for tool in state.tool_context.tools}
    if phase == TddPhase.RED:
        open_work = RED_WAYS_FORWARD
        if UPDATE_PLAN_TOOL_NAME in tools:
            open_work = f"{open_work} {RED_DUPLICATE_WAY}"
        return f"TDD cycle incomplete: RED. {PHASE_RULES[TddPhase.RED]}: {_red_fact(state)}. {open_work}"
    if phase == TddPhase.GREEN:
        fact = _last_run_fact(state, TddPhase.GREEN)
        return (f"TDD cycle incomplete: GREEN. {PHASE_RULES[TddPhase.GREEN]}: {fact}. Implement "
                f"the code the tests describe and run RunTests until every test passes. {BACK_TO_RED}")
    figure = "not measured yet" if ledger.coverage is None else f"{ledger.coverage:.1f}%"
    fact = _last_run_fact(state, TddPhase.REFACTOR)
    return (f"TDD cycle incomplete: REFACTOR. {PHASE_RULES[TddPhase.REFACTOR]}: {fact}. It is "
            "mandatory: improve the code and the tests and raise line + branch coverage (a good rule of thumb is "
            f"{COVERAGE_RULE_OF_THUMB:.0f}%; last measured: {figure}), then run RunTests until every test passes.")


def user_input_waiting(context: Any) -> bool:
    queue = getattr(context, "command_queue", None)
    if queue is None or getattr(context, "agent_id", None):
        return False
    return any(command.agent_id is None and command.mode != "task-notification" and not command.is_meta
               for command in queue.snapshot())


TEXT_ONLY_STOPS_BEFORE_YIELD = 2
STOP_HOOK_FEEDBACK_PREFIX = "Stop hook feedback:"


def blocked_text_only_stops(messages: Sequence[Any]) -> int:
    count = 0
    index = len(messages) - 1
    while index >= 0:
        answered = False
        while index >= 0 and isinstance(messages[index], AIMessage) and not messages[index].tool_calls:
            answered = True
            index -= 1
        blocked = False
        while index >= 0 and isinstance(messages[index], HumanMessage) \
                and str(messages[index].content).startswith(STOP_HOOK_FEEDBACK_PREFIX):
            blocked = True
            index -= 1
        if not (answered and blocked):
            break
        count += 1
    return count


async def tdd_phase_incomplete_hook(state: LoopState, config: RunConfig) -> StopHookResult:
    app_state = state.tool_context.get_app_state()
    ledger = app_state.phase_ledger

    if ledger.is_cycle_complete:
        return StopHookResult()
    if user_input_waiting(state.tool_context):
        log_for_debugging("TDD stop hook: the user's queued input ends the turn; the cycle stays incomplete")
        return StopHookResult()
    if blocked_text_only_stops(state.messages) >= TEXT_ONLY_STOPS_BEFORE_YIELD:
        log_for_debugging("TDD stop hook: repeated text-only stops end the turn; the cycle stays incomplete")
        return StopHookResult(prevent_continuation=True)

    current = app_state.tdd_plan.current
    msg = incomplete_cycle_message(ledger, state)
    if current is not None:
        msg = f"Current sub-requirement {current.id}: {current.text}\n\n{msg}"

    if any(getattr(tool, "name", None) == ASK_USER_QUESTION_TOOL_NAME for tool in state.tool_context.tools):
        msg = f"{msg} {ASK_THE_USER} {PLAIN_TEXT_QUESTION}"
    feedback = get_stop_hook_message(HookBlockingError(blocking_error=msg, command=TDD_STOP_HOOK_COMMAND))
    return StopHookResult(blocking_errors=(HumanMessage(content=feedback, additional_kwargs={"is_meta": True}),))
