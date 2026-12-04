from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, TypeAlias

from langchain_core.messages import HumanMessage

from app.types.hooks import AggregatedHookResult, get_stop_hook_message
from app.utils.debug import TERMINAL
from app.utils.hooks.hooks import execute_stop_hooks
from app.utils.messages import (
    Message,
    StopHookInfo,
    StopHookSummaryMessage,
    create_stop_hook_summary_message,
)
from app.utils.shell_command import is_aborted

if TYPE_CHECKING:
    from app.query.config import RunConfig
    from app.query.state import LoopState


@dataclass(frozen=True, slots=True)
class StopHookResult:
    blocking_errors: tuple[Message, ...] = ()
    prevent_continuation: bool = False
    messages: tuple[Any, ...] = ()

    def __post_init__(self) -> None:
        if self.prevent_continuation and self.blocking_errors:
            object.__setattr__(self, "blocking_errors", ())


StopHooks: TypeAlias = Callable[["LoopState", "RunConfig"], Awaitable[StopHookResult]]

logger = logging.getLogger("TDDOrchestrator.Hooks")


def _permission_mode(state: LoopState) -> str | None:
    try:
        return str(state.tool_context.get_app_state().tool_permission_context.mode)
    except Exception:
        return None


async def handle_stop_hooks(
    state: LoopState, messages: Sequence[Message], stop_hook_active: bool
) -> StopHookResult:
    context = state.tool_context
    cancel = getattr(context, "cancel", None)
    blocking: list[Message] = []
    prevented = False
    summary = _SummaryTracker()
    try:
        async for result in execute_stop_hooks(
            context, _permission_mode(state), cancel, stop_hook_active, messages
        ):
            summary.track(result)
            if result.blocking_error is not None:
                blocking.append(
                    HumanMessage(
                        content=get_stop_hook_message(result.blocking_error),
                        additional_kwargs={"is_meta": True},
                    )
                )
            if result.prevent_continuation:
                prevented = True
                logger.info("Stop hook prevented continuation: %s", result.stop_reason)
            if is_aborted(cancel):
                return StopHookResult(prevent_continuation=True)
    except Exception:
        logger.exception("Stop hooks failed", extra=TERMINAL)
        return StopHookResult()
    shown = summary.message()
    if prevented:
        return StopHookResult(prevent_continuation=True, messages=shown)
    return StopHookResult(blocking_errors=tuple(blocking), messages=shown)


class _SummaryTracker:
    def __init__(self) -> None:
        self.tool_use_id: str | None = None
        self.hook_count = 0
        self.infos: list[StopHookInfo] = []
        self.errors: list[str] = []
        self.prevented = False
        self.stop_reason = ""
        self.has_output = False

    def track(self, result: AggregatedHookResult) -> None:
        if result.progress is not None:
            self.hook_count += 1
            if result.progress.command:
                self.infos.append(StopHookInfo(command=result.progress.command,
                                               prompt_text=result.progress.prompt_text))
        attachment = result.attachment
        if attachment is not None and attachment.hook_event in ("Stop", "SubagentStop"):
            self.tool_use_id = self.tool_use_id or attachment.tool_use_id
            if attachment.type == "hook_non_blocking_error":
                self.errors.append(attachment.stderr or f"Exit code {attachment.exit_code}")
                self.has_output = True
            elif attachment.type == "hook_error_during_execution":
                self.errors.append(str(attachment.content))
                self.has_output = True
            elif attachment.type == "hook_success" and ((attachment.stdout or "").strip()
                                                        or (attachment.stderr or "").strip()):
                self.has_output = True
            if attachment.duration_ms is not None and attachment.command is not None:
                for index, info in enumerate(self.infos):
                    if info.command == attachment.command and info.duration_ms is None:
                        self.infos[index] = replace(info, duration_ms=attachment.duration_ms)
                        break
        if result.blocking_error is not None:
            self.has_output = True
            self.errors.append(result.blocking_error.blocking_error)
        if result.prevent_continuation:
            self.prevented = True
            self.stop_reason = result.stop_reason or "Stop hook prevented continuation"

    def message(self) -> tuple[StopHookSummaryMessage, ...]:
        if self.hook_count == 0:
            return ()
        return (create_stop_hook_summary_message(
            self.hook_count, self.infos, self.errors, self.prevented, self.stop_reason, self.has_output,
            "suggestion", self.tool_use_id),)


def _in_plan_mode(state: LoopState) -> bool:
    from app.types.permissions import PermissionMode

    try:
        return bool(state.tool_context.get_app_state().tool_permission_context.mode == PermissionMode.PLAN)
    except Exception:
        return False


def build_stop_hooks_runner() -> StopHooks:
    from app.tdd.plan_advance import advance_plan
    from app.tdd.stop_hook import tdd_phase_incomplete_hook
    from app.tools.ask_user_question_tool.ask_user_question_tool import (
        awaiting_user_answer,
    )

    async def run_stop_hooks(state: LoopState, config: RunConfig) -> StopHookResult:
        is_worker = bool(getattr(state.tool_context, "agent_id", None))
        tdd = StopHookResult()
        if not is_worker:
            if awaiting_user_answer(state.messages) is not None:
                return StopHookResult(prevent_continuation=True)
            if not _in_plan_mode(state):
                advanced = advance_plan(state)
                tdd = advanced if advanced is not None else await tdd_phase_incomplete_hook(state, config)
                if tdd.prevent_continuation:
                    return tdd
        configured = await handle_stop_hooks(state, state.messages, bool(state.stop_hook_active))
        if configured.prevent_continuation:
            return configured
        return StopHookResult(blocking_errors=(*tdd.blocking_errors, *configured.blocking_errors),
                              messages=configured.messages)

    return run_stop_hooks


__all__ = ["build_stop_hooks_runner", "handle_stop_hooks"]
