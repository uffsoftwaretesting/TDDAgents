from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from app.types.permissions import (
    PermissionBehavior,
    PermissionMode,
    PermissionResult,
    PermissionRule,
    PermissionRuleSource,
    ToolPermissionContext,
    permission_mode_title,
)
from app.utils.messages import (
    auto_reject_message,
    dont_ask_reject_message,
)
from app.utils.permissions.classifier_decision import is_auto_mode_allowlisted_tool
from app.utils.permissions.dangerous_patterns import strip_dangerous_permissions
from app.utils.permissions.denial_tracking import (
    MAX_TOTAL_DENIALS,
    DenialTrackingState,
    create_denial_tracking_state,
    record_denial,
    record_success,
    should_fallback_to_prompting,
)
from app.utils.permissions.permission_rule_parser import permission_rule_value_to_string
from app.utils.permissions.permission_update import (
    apply_permission_updates,
    parse_permission_updates,
    persist_permission_updates,
    settings_locations_for,
    supports_persistence,
)
from app.utils.settings.constants import SOURCE_DISPLAY_NAMES

if TYPE_CHECKING:
    from app.tool import Tool, ToolContext


async def has_permissions_to_use_tool(
    tool: Tool,
    input_args: dict[str, Any],
    context: ToolContext,
    tool_use_id: str = "",
) -> PermissionResult:
    result = await _has_permissions_to_use_tool_inner(tool, input_args, context)
    perm_ctx = extract_permission_context(context)
    if result.behavior == PermissionBehavior.ALLOW:
        reset_denials_on_allow(context, perm_ctx)
        return result
    if result.behavior == PermissionBehavior.ASK and perm_ctx.mode == PermissionMode.AUTO:
        return await auto_mode_decision(result, tool, input_args, context, perm_ctx)
    return await resolve_ask_without_prompt(result, tool, input_args, context, tool_use_id)


async def resolve_ask_without_prompt(
    result: PermissionResult,
    tool: Tool,
    input_args: dict[str, Any],
    context: ToolContext,
    tool_use_id: str = "",
) -> PermissionResult:
    if result.behavior != PermissionBehavior.ASK:
        return result
    perm_ctx = extract_permission_context(context)
    if perm_ctx.mode == PermissionMode.DONT_ASK:
        return PermissionResult(
            behavior=PermissionBehavior.DENY,
            message=dont_ask_reject_message(tool.name),
            decision_reason={"type": "mode", "mode": PermissionMode.DONT_ASK},
        )
    if perm_ctx.should_avoid_permission_prompts:
        hook_decision = await run_permission_request_hooks_for_headless_agent(
            tool, input_args, tool_use_id, context, perm_ctx.mode
        )
        if hook_decision is not None:
            return hook_decision
        return PermissionResult(
            behavior=PermissionBehavior.DENY,
            message=auto_reject_message(tool.name),
            decision_reason={"type": "asyncAgent", "reason": "Permission prompts are not available in this context"},
        )
    return result


def _updated_input_or_fallback(result: PermissionResult, input_args: dict[str, Any]) -> dict[str, Any]:
    return result.updated_input if result.updated_input is not None else input_args


def can_sandbox_auto_allow(tool: Tool, input_args: Mapping[str, Any], context: Any) -> bool:
    if tool.name != "Bash":
        return False
    sandbox = getattr(context, "sandbox_manager", None)
    if sandbox is None or not sandbox.is_sandboxing_enabled() or not sandbox.is_auto_allow_bash_if_sandboxed_enabled():
        return False
    from app.tools.bash_tool.should_use_sandbox import should_use_sandbox

    return should_use_sandbox(input_args, sandbox)


async def _has_permissions_to_use_tool_inner(
    tool: Tool,
    input_args: dict[str, Any],
    context: ToolContext,
) -> PermissionResult:
    if context.cancel.cancelled:
        return PermissionResult(
            behavior=PermissionBehavior.DENY,
            message="Operation cancelled.",
            decision_reason={"type": "other", "reason": "cancelled"},
        )

    phase_denial = tdd_phase_denial(tool, input_args, context)
    if phase_denial is not None:
        return phase_denial

    perm_ctx = extract_permission_context(context)

    deny_rule = get_deny_rule_for_tool(perm_ctx, tool.name)
    if deny_rule is not None:
        return PermissionResult(
            behavior=PermissionBehavior.DENY,
            message=f"Permission to use {tool.name} has been denied.",
            decision_reason={"type": "rule", "rule": deny_rule},
        )

    ask_rule = get_ask_rule_for_tool(perm_ctx, tool.name)
    if ask_rule is not None and not can_sandbox_auto_allow(tool, input_args, context):
        return PermissionResult(
            behavior=PermissionBehavior.ASK,
            message=create_permission_request_message(tool.name),
            decision_reason={"type": "rule", "rule": ask_rule},
        )

    tool_perm_res = await tool_permission_result(tool, input_args, context)

    if tool_perm_res.behavior == PermissionBehavior.DENY:
        return tool_perm_res

    if tool_perm_res.behavior == PermissionBehavior.ASK and requires_user_interaction(tool, input_args):
        return tool_perm_res
    if is_ask_rule_reason(tool_perm_res) or is_safety_check_ask(tool_perm_res):
        return tool_perm_res

    mode = perm_ctx.mode
    should_bypass = mode == PermissionMode.BYPASS_PERMISSIONS or (
        mode == PermissionMode.PLAN and perm_ctx.is_bypass_permissions_mode_available
    )
    if should_bypass:
        return PermissionResult(
            behavior=PermissionBehavior.ALLOW,
            updated_input=_updated_input_or_fallback(tool_perm_res, input_args),
            decision_reason={"type": "mode", "mode": mode},
        )

    allow_rule = get_allow_rule_for_tool(perm_ctx, tool.name)
    if allow_rule is not None:
        return PermissionResult(
            behavior=PermissionBehavior.ALLOW,
            updated_input=_updated_input_or_fallback(tool_perm_res, input_args),
            decision_reason={"type": "rule", "rule": allow_rule},
        )

    if tool_perm_res.behavior == PermissionBehavior.PASSTHROUGH:
        return replace(
            tool_perm_res,
            behavior=PermissionBehavior.ASK,
            message=create_permission_request_message(tool.name, tool_perm_res.decision_reason),
        )
    return tool_perm_res


logger = logging.getLogger("TDDOrchestrator.Permissions")


def mcp_info_from_string(tool_string: str) -> tuple[str, str | None] | None:
    parts = tool_string.split("__")
    if len(parts) < 2 or parts[0] != "mcp" or not parts[1]:
        return None
    tool = "__".join(parts[2:]) if len(parts) > 2 else None
    return parts[1], tool


def tool_name_matches_rule(rule_tool_name: str, tool_name: str) -> bool:
    if rule_tool_name == tool_name:
        return True
    rule_info = mcp_info_from_string(rule_tool_name)
    tool_info = mcp_info_from_string(tool_name)
    return (
        rule_info is not None
        and tool_info is not None
        and rule_info[1] in (None, "*")
        and rule_info[0] == tool_info[0]
    )


def rule_matches(rule: PermissionRule, tool_name: str, input_content: str | None = None) -> bool:
    if not tool_name_matches_rule(rule.tool_name, tool_name):
        return False

    if rule.rule_content is None:
        return True

    if input_content is None:
        return False

    if rule.rule_content.endswith("*"):
        prefix = rule.rule_content[:-1]
        return input_content.startswith(prefix)

    return rule.rule_content == input_content


def get_rule_for_tool(
    rules: Sequence[PermissionRule],
    tool_name: str,
    input_content: str | None = None,
) -> PermissionRule | None:
    for rule in rules:
        if rule_matches(rule, tool_name, input_content):
            return rule
    return None


def get_deny_rule_for_tool(
    context: ToolPermissionContext,
    tool_name: str,
    input_content: str | None = None,
) -> PermissionRule | None:
    return get_rule_for_tool(context.always_deny_rules, tool_name, input_content)


def get_ask_rule_for_tool(
    context: ToolPermissionContext,
    tool_name: str,
    input_content: str | None = None,
) -> PermissionRule | None:
    return get_rule_for_tool(context.always_ask_rules, tool_name, input_content)


def get_allow_rule_for_tool(
    context: ToolPermissionContext,
    tool_name: str,
    input_content: str | None = None,
) -> PermissionRule | None:
    return get_rule_for_tool(context.always_allow_rules, tool_name, input_content)


def extract_permission_context(context: ToolContext) -> ToolPermissionContext:
    if hasattr(context, "permission_context") and isinstance(context.permission_context, ToolPermissionContext):
        return context.permission_context

    if hasattr(context, "get_app_state"):
        try:
            app_state = context.get_app_state()
            if hasattr(app_state, "tool_permission_context") and isinstance(
                app_state.tool_permission_context, ToolPermissionContext
            ):
                return app_state.tool_permission_context
        except Exception:
            pass

    from app.tool import (
        get_empty_tool_permission_context,
    )

    return get_empty_tool_permission_context()


def tdd_phase_denial(tool: Tool, input_args: dict[str, Any], context: ToolContext) -> PermissionResult | None:
    try:
        app_state = context.get_app_state()
        ledger = getattr(app_state, "phase_ledger", None)
        if ledger is None or app_state.tdd_plan.current is None:
            return None
        from app.tdd.phase_permissions import check_tdd_phase_permission
        from app.tools.agent_tool.agent_memory import agent_memory_target
        from app.utils.plans import session_plan_target

        raw_path = input_args.get("file_path") or input_args.get("path")
        from app.utils.memory_file_detection import auto_memory_target

        memory = bool(raw_path) and (agent_memory_target(context, str(raw_path)) is not None
                                     or auto_memory_target(context, str(raw_path)) is not None)
        plan_file = bool(raw_path) and session_plan_target(context, str(raw_path)) is not None
        from app.utils.cwd import get_original_cwd_for
        from app.utils.path import tracked_cwd_offset

        config = getattr(app_state, "project_config", None)
        permitted, reason = check_tdd_phase_permission(
            tool, input_args, ledger, rules=config.rules if config is not None else None,
            root=get_original_cwd_for(context), agent_memory=memory, plan_file=plan_file,
            cwd_offset=tracked_cwd_offset(context))
    except Exception as exc:
        logger.exception("TDD phase check failed for %s", tool.name)
        reason = f"TDD phase check failed for {tool.name}: {exc}"
        return PermissionResult(
            behavior=PermissionBehavior.DENY,
            message=reason,
            decision_reason={"type": "phase_rule", "phase": None, "reason": reason},
        )
    if permitted:
        return None
    if config is None:
        from app.tdd.project_config import invalid_project_config_note

        reason += invalid_project_config_note(getattr(app_state, "project_config_issues", ()))
    return PermissionResult(
        behavior=PermissionBehavior.DENY,
        message=reason,
        decision_reason={"type": "phase_rule", "phase": ledger.phase, "reason": reason},
    )


def requires_user_interaction(tool: Tool, input_args: dict[str, Any]) -> bool:
    fn = getattr(tool, "requires_user_interaction", None)
    if not callable(fn):
        return False
    try:
        return bool(fn(input_args))
    except TypeError:
        return bool(fn())


def is_ask_rule_reason(result: PermissionResult) -> bool:
    reason = result.decision_reason or {}
    rule = reason.get("rule")
    return (
        result.behavior == PermissionBehavior.ASK
        and reason.get("type") == "rule"
        and isinstance(rule, PermissionRule)
        and rule.rule_behavior == PermissionBehavior.ASK
    )


def is_safety_check_ask(result: PermissionResult) -> bool:
    return result.behavior == PermissionBehavior.ASK and (result.decision_reason or {}).get("type") == "safetyCheck"


async def tool_permission_result(tool: Tool, input_args: dict[str, Any], context: ToolContext) -> PermissionResult:
    result = PermissionResult(behavior=PermissionBehavior.PASSTHROUGH)
    try:
        res = tool.check_permissions(input_args, context)
        if asyncio.iscoroutine(res):
            res = await res
        if isinstance(res, PermissionResult):
            result = res
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Permission check of %s raised; treating it as passthrough", tool.name)
    return result


async def check_rule_based_permissions(
    tool: Tool,
    input_args: dict[str, Any],
    context: ToolContext,
) -> PermissionResult | None:
    phase_denial = tdd_phase_denial(tool, input_args, context)
    if phase_denial is not None:
        return phase_denial

    perm_ctx = extract_permission_context(context)

    deny_rule = get_deny_rule_for_tool(perm_ctx, tool.name)
    if deny_rule is not None:
        return PermissionResult(
            behavior=PermissionBehavior.DENY,
            message=f"Permission to use {tool.name} has been denied.",
            decision_reason={"type": "rule", "rule": deny_rule},
        )

    ask_rule = get_ask_rule_for_tool(perm_ctx, tool.name)
    if ask_rule is not None and not can_sandbox_auto_allow(tool, input_args, context):
        return PermissionResult(
            behavior=PermissionBehavior.ASK,
            message=create_permission_request_message(tool.name),
            decision_reason={"type": "rule", "rule": ask_rule},
        )

    result = await tool_permission_result(tool, input_args, context)
    if result.behavior == PermissionBehavior.DENY:
        return result
    if is_ask_rule_reason(result) or is_safety_check_ask(result):
        return result
    return None


AGENT_TOOL_NAME = "Agent"
REPL_TOOL_NAME = "REPL"

SAFETY_CHECK_HEADLESS_REASON = (
    "Safety check requires interactive approval and permission prompts are not available in this context"
)
TRANSCRIPT_TOO_LONG_ABORT = (
    "Agent aborted: auto mode classifier transcript exceeded context window in headless mode"
)
TRANSCRIPT_TOO_LONG_REASON = (
    "Auto mode classifier transcript exceeded context window — falling back to manual approval"
)
DENIAL_LIMIT_ABORT = "Agent aborted: too many classifier denials in headless mode"


def current_denial_state(context: ToolContext) -> DenialTrackingState:
    local = getattr(context, "local_denial_tracking", None)
    if local is not None:
        local_state: DenialTrackingState = local.state
        return local_state
    state = context.get_app_state().denial_tracking
    return state if state is not None else create_denial_tracking_state()


def persist_denial_state(context: ToolContext, new_state: DenialTrackingState) -> None:
    local = getattr(context, "local_denial_tracking", None)
    if local is not None:
        local.state = new_state
        return

    def update(prev: Any) -> Any:
        if prev.denial_tracking is new_state:
            return prev
        return replace(prev, denial_tracking=new_state)

    context.set_app_state(update)


def reset_denials_on_allow(context: ToolContext, perm_ctx: ToolPermissionContext) -> None:
    if perm_ctx.mode != PermissionMode.AUTO:
        return
    state = getattr(context, "local_denial_tracking", None)
    current = state.state if state is not None else context.get_app_state().denial_tracking
    if current is not None and current.consecutive_denials > 0:
        persist_denial_state(context, record_success(current))


class AutoModeAbortError(Exception):
    ...


def _with_accept_edits(context: ToolContext) -> ToolContext:
    perm_ctx = extract_permission_context(context)
    accept = replace(perm_ctx, mode=PermissionMode.ACCEPT_EDITS)
    get_state = context.get_app_state

    def get_app_state() -> Any:
        return replace(get_state(), tool_permission_context=accept)

    permission_context = accept if getattr(context, "permission_context", None) is not None else None
    return replace(context, get_app_state=get_app_state, permission_context=permission_context)


def handle_denial_limit_exceeded(
    denial_state: DenialTrackingState,
    perm_ctx: ToolPermissionContext,
    classifier_reason: str,
    result: PermissionResult,
    context: ToolContext,
) -> PermissionResult | None:
    if not should_fallback_to_prompting(denial_state):
        return None
    hit_total = denial_state.total_denials >= MAX_TOTAL_DENIALS
    if hit_total:
        warning = (
            f"{denial_state.total_denials} actions were blocked this session. "
            "Please review the transcript before continuing."
        )
    else:
        warning = (
            f"{denial_state.consecutive_denials} consecutive actions were blocked. "
            "Please review the transcript before continuing."
        )
    if perm_ctx.should_avoid_permission_prompts:
        raise AutoModeAbortError(DENIAL_LIMIT_ABORT)
    logger.warning("Classifier denial limit exceeded, falling back to prompting: %s", warning)
    if hit_total:
        persist_denial_state(context, replace(denial_state, total_denials=0, consecutive_denials=0))
    reason = result.decision_reason or {}
    original = reason.get("classifier") if reason.get("type") == "classifier" else "auto-mode"
    return replace(
        result,
        decision_reason={
            "type": "classifier",
            "classifier": original,
            "reason": f"{warning}\n\nLatest blocked action: {classifier_reason}",
        },
    )


async def auto_mode_decision(
    result: PermissionResult,
    tool: Tool,
    input_args: dict[str, Any],
    context: ToolContext,
    perm_ctx: ToolPermissionContext,
) -> PermissionResult:
    from app.utils.permissions.yolo_classifier import (
        build_classifier_unavailable_message,
        build_yolo_rejection_message,
        cached_tddagents_md,
        classify_yolo_action,
        format_action_for_classifier,
    )

    reason = result.decision_reason or {}
    if reason.get("type") == "safetyCheck" and not reason.get("classifierApprovable"):
        if perm_ctx.should_avoid_permission_prompts:
            return PermissionResult(
                behavior=PermissionBehavior.DENY,
                message=result.message,
                decision_reason={"type": "asyncAgent", "reason": SAFETY_CHECK_HEADLESS_REASON},
            )
        return result
    if requires_user_interaction(tool, input_args):
        return result

    denial_state = current_denial_state(context)

    if tool.name not in (AGENT_TOOL_NAME, REPL_TOOL_NAME):
        try:
            pending = tool.check_permissions(input_args, _with_accept_edits(context))
            fast = await pending if inspect.isawaitable(pending) else pending
        except Exception:
            fast = None
        if fast is not None and fast.behavior == PermissionBehavior.ALLOW:
            persist_denial_state(context, record_success(denial_state))
            return PermissionResult(
                behavior=PermissionBehavior.ALLOW,
                updated_input=fast.updated_input if fast.updated_input is not None else input_args,
                decision_reason={"type": "mode", "mode": PermissionMode.AUTO.value},
            )

    if is_auto_mode_allowlisted_tool(tool.name):
        persist_denial_state(context, record_success(denial_state))
        return PermissionResult(
            behavior=PermissionBehavior.ALLOW,
            updated_input=input_args,
            decision_reason={"type": "mode", "mode": PermissionMode.AUTO.value},
        )

    classify = getattr(context, "auto_mode_classifier", None) or classify_yolo_action
    verdict = await classify(
        tuple(getattr(context, "messages", ()) or ()),
        format_action_for_classifier(tool.name, input_args),
        tuple(getattr(context, "tools", ()) or ()),
        perm_ctx,
        context.cancel,
        tddagents_md=cached_tddagents_md(str(getattr(context, "run_id", "") or "")),
    )

    if verdict.should_block:
        if verdict.transcript_too_long:
            if perm_ctx.should_avoid_permission_prompts:
                raise AutoModeAbortError(TRANSCRIPT_TOO_LONG_ABORT)
            logger.warning("Auto mode classifier transcript too long, falling back to normal permission handling")
            return replace(result, decision_reason={"type": "other", "reason": TRANSCRIPT_TOO_LONG_REASON})
        if verdict.unavailable:
            logger.warning("Auto mode classifier unavailable, denying with retry guidance (fail closed)")
            return PermissionResult(
                behavior=PermissionBehavior.DENY,
                message=build_classifier_unavailable_message(tool.name, verdict.model),
                decision_reason={"type": "classifier", "classifier": "auto-mode", "reason": "Classifier unavailable"},
            )
        new_state = record_denial(denial_state)
        persist_denial_state(context, new_state)
        logger.warning("Auto mode classifier blocked action: %s", verdict.reason)
        limited = handle_denial_limit_exceeded(new_state, perm_ctx, verdict.reason, result, context)
        if limited is not None:
            return limited
        return PermissionResult(
            behavior=PermissionBehavior.DENY,
            message=build_yolo_rejection_message(verdict.reason),
            decision_reason={"type": "classifier", "classifier": "auto-mode", "reason": verdict.reason},
        )

    persist_denial_state(context, record_success(denial_state))
    return PermissionResult(
        behavior=PermissionBehavior.ALLOW,
        updated_input=input_args,
        decision_reason={"type": "classifier", "classifier": "auto-mode", "reason": verdict.reason},
    )


PERMISSION_REQUEST_EVENT = "PermissionRequest"


def permission_request_decision(outcome: Any) -> Mapping[str, Any] | None:
    decision = getattr(outcome, "permission_request_result", None)
    if not isinstance(decision, Mapping) or decision.get("behavior") not in ("allow", "deny"):
        return None
    updates = decision.get("updatedPermissions")
    if updates is not None and parse_permission_updates(updates) is None:
        logger.warning("Ignoring a PermissionRequest decision with malformed updatedPermissions.")
        return None
    return decision


def apply_hook_permission_updates(updates: Any, context: ToolContext) -> None:
    persist_permissions(parse_permission_updates(updates) or (), context)


def persist_permissions(updates: Sequence[Any], context: ToolContext) -> bool:
    if not updates:
        return False
    current = extract_permission_context(context)
    locations = settings_locations_for(current)
    if locations is not None:
        persist_permission_updates(updates, locations)

    def apply(state: Any) -> Any:
        updated = strip_dangerous_permissions(apply_permission_updates(state.tool_permission_context, updates))
        return replace(state, tool_permission_context=updated)

    from app.tool import root_set_app_state

    root_set_app_state(context)(apply)
    return any(supports_persistence(update.destination) for update in updates)


async def run_permission_request_hooks_for_headless_agent(
    tool: Tool,
    input_args: dict[str, Any],
    tool_use_id: str,
    context: ToolContext,
    permission_mode: PermissionMode | str,
) -> PermissionResult | None:
    from app.utils.hooks.hooks import execute_permission_request_hooks

    try:
        async for result in execute_permission_request_hooks(
            context, tool.name, tool_use_id, input_args, str(permission_mode), None,
            getattr(context, "cancel", None),
        ):
            decision = permission_request_decision(result)
            if decision is None:
                continue
            return await _apply_decision(decision, tool, input_args, context)
    except Exception:
        logger.exception("PermissionRequest hook failed for headless agent")
    return None


async def _apply_decision(
    decision: Mapping[str, Any], tool: Tool, input_args: dict[str, Any], context: ToolContext
) -> PermissionResult:
    if decision["behavior"] == "allow":
        updated = decision.get("updatedInput")
        final_input = dict(updated) if isinstance(updated, Mapping) else input_args
        if isinstance(updated, Mapping):
            recheck = await check_rule_based_permissions(tool, final_input, context)
            if recheck is not None and recheck.behavior == PermissionBehavior.DENY:
                return recheck
        apply_hook_permission_updates(decision.get("updatedPermissions"), context)
        return PermissionResult(
            behavior=PermissionBehavior.ALLOW,
            updated_input=final_input,
            decision_reason={"type": "hook", "hookName": PERMISSION_REQUEST_EVENT},
        )
    message = decision.get("message")
    if decision.get("interrupt") is True:
        logger.info("Hook interrupt: tool=%s hookMessage=%s", tool.name, message)
        context.cancel.cancel()
    return PermissionResult(
        behavior=PermissionBehavior.DENY,
        message=str(message) if message else "Permission denied by hook",
        decision_reason={"type": "hook", "hookName": PERMISSION_REQUEST_EVENT, "reason": message},
    )


def permission_rule_source_display_string(source: PermissionRuleSource | str) -> str:
    try:
        return SOURCE_DISPLAY_NAMES[PermissionRuleSource(source)]
    except ValueError:
        return str(source)


def _subcommand_message(tool_name: str, reasons: Any) -> str:
    from app.utils.bash.commands import extract_output_redirections

    needs: list[str] = []
    if isinstance(reasons, Mapping):
        for cmd, result in reasons.items():
            if getattr(result, "behavior", None) in ("ask", "passthrough"):
                if tool_name == "Bash":
                    extraction = extract_output_redirections(cmd)
                    needs.append(extraction.command_without_redirections if extraction.redirections else cmd)
                else:
                    needs.append(cmd)
    if needs:
        part = "part" if len(needs) == 1 else "parts"
        verb = "requires" if len(needs) == 1 else "require"
        return (
            f"This {tool_name} command contains multiple operations. "
            f"The following {part} {verb} approval: {', '.join(needs)}"
        )
    return f"This {tool_name} command contains multiple operations that require approval"


def create_permission_request_message(
    tool_name: str,
    decision_reason: Mapping[str, Any] | None = None,
) -> str:
    if decision_reason:
        reason_type = decision_reason.get("type")
        if reason_type == "hook":
            hook_name = decision_reason.get("hookName")
            reason = decision_reason.get("reason")
            if reason:
                return f"Hook '{hook_name}' blocked this action: {reason}"
            return f"Hook '{hook_name}' requires approval for this {tool_name} command"
        if reason_type == "rule":
            rule = decision_reason.get("rule")
            if isinstance(rule, PermissionRule):
                rule_string = permission_rule_value_to_string(rule.tool_name, rule.rule_content)
                source_string = permission_rule_source_display_string(rule.source)
                return (
                    f"Permission rule '{rule_string}' from {source_string} requires approval "
                    f"for this {tool_name} command"
                )
        if reason_type == "subcommandResults":
            return _subcommand_message(tool_name, decision_reason.get("reasons"))
        if reason_type in ("workingDir", "safetyCheck", "other", "asyncAgent"):
            return str(decision_reason.get("reason"))
        if reason_type == "mode":
            title = permission_mode_title(decision_reason.get("mode", PermissionMode.DEFAULT))
            return f"Current permission mode ({title}) requires approval for this {tool_name} command"
    return f"The agent requested permissions to use {tool_name}, but you haven't granted it yet."


__all__ = [
    "DENIAL_LIMIT_ABORT",
    "PERMISSION_REQUEST_EVENT",
    "SAFETY_CHECK_HEADLESS_REASON",
    "TRANSCRIPT_TOO_LONG_ABORT",
    "TRANSCRIPT_TOO_LONG_REASON",
    "AutoModeAbortError",
    "apply_hook_permission_updates",
    "auto_mode_decision",
    "create_permission_request_message",
    "current_denial_state",
    "handle_denial_limit_exceeded",
    "has_permissions_to_use_tool",
    "permission_request_decision",
    "permission_rule_source_display_string",
    "persist_denial_state",
    "reset_denials_on_allow",
    "resolve_ask_without_prompt",
    "run_permission_request_hooks_for_headless_agent",
]
