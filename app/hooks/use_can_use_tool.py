from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.components.permissions.permission_dialog import PermissionDialog
from app.components.permissions.permission_options import (
    EXIT_PLAN_MODE_TOOL_NAME,
    PermissionOption,
    permission_options,
)
from app.components.permissions.permission_request import permission_dialog
from app.tdd.tdd_plan_tool.tdd_plan_tool import UPDATE_PLAN_TOOL_NAME
from app.tools.ask_user_question_tool.ask_user_question_tool import (
    ASK_USER_QUESTION_TOOL_NAME,
)
from app.types.permissions import PermissionBehavior, PermissionResult
from app.utils.messages import REJECT_MESSAGE, REJECT_MESSAGE_WITH_REASON_PREFIX
from app.utils.permissions.filesystem import permission_cwd
from app.utils.permissions.permission_setup import set_permission_mode
from app.utils.permissions.permissions import (
    extract_permission_context,
    has_permissions_to_use_tool,
    persist_permissions,
    run_permission_request_hooks_for_headless_agent,
)


@dataclass(frozen=True, slots=True)
class PermissionPrompt:
    tool_name: str
    description: str
    message: str
    input: dict[str, Any]
    options: tuple[PermissionOption, ...] = field(default_factory=tuple)
    agent: str | None = None
    dialog: PermissionDialog | None = None
    recheck: Callable[[], Awaitable[PermissionResult | None]] | None = None


@dataclass(frozen=True, slots=True)
class PermissionAnswer:
    value: str
    feedback: str | None = None
    cancelled: bool = False
    rechecked: PermissionResult | None = None


AskUser = Callable[[PermissionPrompt], Awaitable[PermissionAnswer]]

PLAN_FEEDBACK_NEEDED = "Tell the Analyst what to change (type it after 3, or just type it), or Esc to cancel."


def selected_preview_annotations(
    questions: Sequence[Mapping[str, Any]], answers: Mapping[str, str]
) -> dict[str, dict[str, str]]:
    annotations: dict[str, dict[str, str]] = {}
    for question in questions:
        text = str(question.get("question", ""))
        answer = answers.get(text)
        selected = next((o for o in question.get("options") or () if answer and o.get("label") == answer), None)
        if selected is not None and selected.get("preview"):
            annotations[text] = {"preview": str(selected["preview"])}
    return annotations


AskQuestions = Callable[[tuple[dict[str, Any], ...]], Awaitable[dict[str, str] | None]]
CanUseTool = Callable[[Any, dict[str, Any], PermissionResult, Any, str], Coroutine[Any, Any, PermissionResult]]


def rejection(feedback: str | None) -> PermissionResult:
    message = f"{REJECT_MESSAGE_WITH_REASON_PREFIX}{feedback}" if feedback else REJECT_MESSAGE
    return PermissionResult(behavior=PermissionBehavior.ASK, message=message)


def _chosen(options: Sequence[PermissionOption], value: str) -> PermissionOption:
    return next((o for o in options if o.value == value), PermissionOption(value, value, reject=True))


def plan_approval_message(plan: str, notice: str = "") -> str:
    lines = ["Here is the plan:", "", plan.rstrip(), "", "Would you like to proceed?"]
    if notice:
        lines.append(notice)
    return "\n".join(lines)


async def approve_plan(tool: Any, input_args: dict[str, Any], context: Any, ask_user: AskUser) -> PermissionResult:
    perm = extract_permission_context(context)
    options = permission_options(tool.name, input_args, None, perm, permission_cwd(context))
    plans = getattr(context, "session_plans", None)
    plan = plans.read(getattr(context, "agent_id", None)) if plans is not None else None
    notice = ""
    while True:
        answer = await ask_user(PermissionPrompt(
            tool_name=tool.name,
            description=tool.description(input_args),
            message=plan_approval_message(plan or "", notice),
            input=input_args,
            options=tuple(options),
            agent=getattr(context, "agent_type", None),
        ))
        if answer.cancelled:
            context.cancel.cancel()
            return rejection(None)
        choice = _chosen(options, answer.value)
        feedback = (answer.feedback or "").strip() or None
        if choice.reject:
            if feedback is None:
                notice = PLAN_FEEDBACK_NEEDED
                continue
            return rejection(feedback)
        mode = next((u.mode for u in choice.updates if u.type == "setMode" and u.mode is not None), None)
        if mode is not None:
            context.set_app_state(lambda state, to=mode: set_permission_mode(state, to))
        return PermissionResult(behavior=PermissionBehavior.ALLOW, updated_input=input_args,
                                decision_reason={"type": "user", "option": choice.value})


def build_interactive_can_use_tool(
    ask_user: AskUser, ask_questions: AskQuestions | None = None
) -> CanUseTool:
    async def can_use_tool(
        tool: Any, input_args: dict[str, Any], result: PermissionResult, context: Any, tool_use_id: str
    ) -> PermissionResult:
        if result.behavior != PermissionBehavior.ASK:
            return result
        perm = extract_permission_context(context)
        hooked = await run_permission_request_hooks_for_headless_agent(
            tool, input_args, tool_use_id, context, perm.mode
        )
        if hooked is not None:
            return hooked
        if tool.name == EXIT_PLAN_MODE_TOOL_NAME:
            return await approve_plan(tool, input_args, context, ask_user)
        if tool.name == ASK_USER_QUESTION_TOOL_NAME and ask_questions is not None:
            answers = await ask_questions(tuple(input_args.get("questions") or ()))
            if answers is None:
                context.cancel.cancel()
                return rejection(None)
            annotations = selected_preview_annotations(input_args.get("questions") or (), answers)
            return PermissionResult(behavior=PermissionBehavior.ALLOW,
                                    updated_input={**input_args, "answers": answers,
                                                   **({"annotations": annotations} if annotations else {})},
                                    decision_reason={"type": "user", "option": "answered"})
        options = permission_options(tool.name, input_args, result.suggestions, perm, permission_cwd(context))

        async def recheck() -> PermissionResult | None:
            if extract_permission_context(context) is perm:
                return None
            fresh = await has_permissions_to_use_tool(tool, input_args, context, tool_use_id)
            return fresh if fresh.behavior == PermissionBehavior.ALLOW else None

        forced_by_hook = (result.decision_reason or {}).get("type") == "hook"
        dialog = None if tool.name == UPDATE_PLAN_TOOL_NAME else permission_dialog(tool, input_args, result, context)
        answer = await ask_user(PermissionPrompt(
            tool_name=tool.name,
            description=tool.description(input_args),
            message=result.message,
            input=input_args,
            options=tuple(options),
            agent=getattr(context, "agent_type", None),
            dialog=dialog,
            recheck=None if forced_by_hook else recheck,
        ))
        if answer.rechecked is not None:
            return answer.rechecked
        choice = _chosen(options, answer.value)
        if choice.reject:
            feedback = (answer.feedback or "").strip() or None
            if feedback is None:
                context.cancel.cancel()
            return rejection(feedback)
        persist_permissions(choice.updates, context)
        return PermissionResult(behavior=PermissionBehavior.ALLOW, updated_input=input_args,
                                decision_reason={"type": "user", "option": choice.value})

    return can_use_tool
