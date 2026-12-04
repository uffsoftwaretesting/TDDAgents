from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from langchain_core.messages import HumanMessage, ToolMessage

from app.constants.tool_limits import (
    MAX_TOOL_RESULT_BYTES,
)
from app.services.tools.tool_hooks import (
    PERMISSION_DENIED_RETRY_MESSAGE,
    resolve_hook_permission_decision,
    run_permission_denied_hooks,
    run_post_tool_use_failure_hooks,
    run_post_tool_use_hooks,
    run_pre_tool_use_hooks,
)
from app.tool import ContextModifier, Tool, ToolResult, find_tool_by_name
from app.utils.messages import (
    SYNTHETIC_TOOL_RESULT_PLACEHOLDER,
    HookAttachment,
    Message,
    ToolCall,
    create_attachment_message,
    messages_for,
)
from app.utils.tool_errors import INPUT_VALIDATION_ERROR, validate_against_schema
from app.utils.tool_result_storage import (
    maybe_persist_large_result,
)

if TYPE_CHECKING:
    from app.tool import ToolContext

CANCEL_MESSAGE = (
    "The user doesn't want to take this action right now. STOP what you are doing and wait "
    "for the user to tell you how to proceed."
)


def _persist_if_oversized(
    result: ToolResult, tool: Tool, tool_name: str, call_id: str, context: ToolContext
) -> ToolResult:
    content = str(result.content)
    declared = getattr(tool, "max_result_size_chars", MAX_TOOL_RESULT_BYTES)
    run_id = str(getattr(context, "run_id", "") or "run")
    root = getattr(getattr(context, "workspace", None), "root", None)
    governed = maybe_persist_large_result(
        content,
        tool_name=tool_name,
        tool_use_id=call_id,
        run_id=run_id,
        working_directory=str(root) if root is not None else ".",
        max_result_size_chars=declared,
    )
    if governed == content:
        return result
    return replace(result, content=governed)


@dataclass(frozen=True, slots=True)
class ToolExecutionOutcome:
    message: ToolMessage
    context_modifier: ContextModifier | None = None
    extra_messages: tuple[Message, ...] = ()


async def run_tool_use(
    tool_call: ToolCall,
    assistant_message: Message,
    context: ToolContext,
    tools: Sequence[Tool],
) -> ToolExecutionOutcome:
    try:
        return await _run_tool_use(tool_call, assistant_message, context, tools)
    except Exception as exc:
        detailed = f"Error calling tool ({tool_call.get('name')}): {exc}"
        msg = ToolMessage(
            content=f"<tool_use_error>{detailed}</tool_use_error>",
            tool_call_id=str(tool_call.get("id") or ""),
            status="error",
            additional_kwargs={"is_error": True, "tool_use_result": detailed},
        )
        return ToolExecutionOutcome(message=msg)


async def _run_tool_use(
    tool_call: ToolCall,
    assistant_message: Message,
    context: ToolContext,
    tools: Sequence[Tool],
) -> ToolExecutionOutcome:
    call_id = str(tool_call.get("id") or "")
    tool_name = str(tool_call.get("name") or "")
    tool_args = tool_call.get("args") or {}

    if context.cancel.cancelled:
        msg = ToolMessage(
            content=CANCEL_MESSAGE,
            tool_call_id=call_id,
            status="error",
            additional_kwargs={"is_error": True},
        )
        return ToolExecutionOutcome(message=msg)

    tool = find_tool_by_name(tools, tool_name)
    if tool is None:
        msg = ToolMessage(
            content=f"<tool_use_error>Error: No such tool available: {tool_name}</tool_use_error>",
            tool_call_id=call_id,
            status="error",
            additional_kwargs={"is_error": True},
        )
        return ToolExecutionOutcome(message=msg)

    from app.tools.synthetic_output_tool.synthetic_output_tool import SYNTHETIC_OUTPUT_TOOL_NAME

    passthrough = getattr(tool, "is_mcp", False) or tool_name == SYNTHETIC_OUTPUT_TOOL_NAME
    schema = None if passthrough else getattr(tool, "input_schema", None)
    schema_error = validate_against_schema(tool_name, schema, tool_args)
    if schema_error is not None:
        msg = ToolMessage(
            content=f"<tool_use_error>{INPUT_VALIDATION_ERROR}: {schema_error}</tool_use_error>",
            tool_call_id=call_id,
            status="error",
            additional_kwargs={"is_error": True, "tool_use_result": f"{INPUT_VALIDATION_ERROR}: {schema_error}"},
        )
        return ToolExecutionOutcome(message=msg)

    validation = tool.validate_input(tool_args, context)
    if not validation.valid:
        error_msg = validation.message or f"Input validation failed for tool {tool_name}"
        msg = ToolMessage(
            content=f"<tool_use_error>{error_msg}</tool_use_error>",
            tool_call_id=call_id,
            status="error",
            additional_kwargs={"is_error": True, "error_code": validation.error_code},
        )
        return ToolExecutionOutcome(message=msg)

    backfill = getattr(tool, "backfill_observable_input", None)
    if callable(backfill) and isinstance(tool_args, dict):
        tool_args = dict(tool_args)
        backfill(tool_args, context)

    hook_args = tool_args if isinstance(tool_args, dict) else {}
    pre = await run_pre_tool_use_hooks(context, tool_name, hook_args, call_id,
                                       tool.get_tool_use_summary(hook_args, context))
    hook_messages: list[Message] = list(messages_for(pre.attachments))
    if pre.stopped:
        msg = ToolMessage(
            content=CANCEL_MESSAGE,
            tool_call_id=call_id,
            status="error",
            additional_kwargs={"is_error": True, "tool_use_result": f"Error: {pre.stop_reason}"},
        )
        return ToolExecutionOutcome(message=msg, extra_messages=tuple(hook_messages))
    hook_verdict = pre.verdict
    if pre.updated_input is not None:
        tool_args = pre.updated_input

    resolved = await resolve_hook_permission_decision(hook_verdict, tool, tool_args, context, call_id)
    permission = resolved.decision
    if permission.behavior == "ask" and context.can_use_tool is not None:
        permission = await context.can_use_tool(tool, resolved.input, permission, context, call_id)
    if permission.behavior != "allow":
        if context.record_permission_denial is not None:
            context.record_permission_denial(tool.name, call_id, resolved.input)
        denied_msg = permission.message
        if pre.prevent_continuation and not denied_msg:
            denied_msg = "Execution stopped by PreToolUse hook" + (f": {pre.stop_reason}" if pre.stop_reason else "")
        msg = ToolMessage(
            content=denied_msg or f"Permission denied for tool: {tool_name}",
            tool_call_id=call_id,
            status="error",
            additional_kwargs={"is_error": True, "permission_behavior": permission.behavior},
        )
        reason = permission.decision_reason or {}
        if reason.get("type") == "classifier" and reason.get("classifier") == "auto-mode":
            retry = await run_permission_denied_hooks(
                context, tool_name, resolved.input, call_id, str(reason.get("reason") or "Permission denied")
            )
            if retry:
                hook_messages.append(
                    HumanMessage(content=PERMISSION_DENIED_RETRY_MESSAGE, additional_kwargs={"is_meta": True})
                )
        return ToolExecutionOutcome(message=msg, extra_messages=tuple(hook_messages))

    effective_args = permission.updated_input if permission.updated_input is not None else resolved.input

    try:
        call_context = replace(context, tool_use_id=call_id, parent_message=assistant_message)
        result = await tool.call(effective_args, call_context)
    except Exception as exc:
        content = f"<tool_use_error>Error calling tool ({tool.name}): {exc}</tool_use_error>"
        failure = await run_post_tool_use_failure_hooks(
            context, tool_name, effective_args if isinstance(effective_args, dict) else {}, str(exc), call_id,
            bool(context.cancel.cancelled),
        )
        msg = ToolMessage(
            content=content,
            tool_call_id=call_id,
            status="error",
            additional_kwargs={"is_error": True},
        )
        return ToolExecutionOutcome(
            message=msg, extra_messages=(*hook_messages, *messages_for(failure.attachments))
        )

    result = _persist_if_oversized(result, tool, tool_name, call_id, context)

    post = await run_post_tool_use_hooks(
        context, tool_name, effective_args if isinstance(effective_args, dict) else {}, str(result.content),
        call_id, bool(getattr(tool, "is_mcp", False)),
    )
    hook_messages.extend(messages_for(post.attachments))
    if post.updated_mcp_tool_output is not None:
        replaced = post.updated_mcp_tool_output
        result = replace(result, content=replaced if isinstance(replaced, str) else json.dumps(replaced))
    hook_messages.extend(result.new_messages)
    if pre.prevent_continuation:
        stopped = create_attachment_message(
            HookAttachment(
                type="hook_stopped_continuation",
                message=pre.stop_reason or "Execution stopped by hook",
                hook_name=f"PreToolUse:{tool_name}",
                tool_use_id=call_id,
                hook_event="PreToolUse",
            )
        )
        if stopped is not None:
            hook_messages.append(stopped)

    message = tool.map_result(result, call_id)

    modifier: ContextModifier | None = None
    if result.context_modifier is not None:
        modifier = ContextModifier(tool_use_id=call_id, modify_context=result.context_modifier)

    return ToolExecutionOutcome(message=message, context_modifier=modifier, extra_messages=tuple(hook_messages))


def yield_missing_tool_results(
    tool_calls: Sequence[ToolCall],
    completed_tool_ids: set[str],
    *,
    cancelled: bool = False,
    message: str | None = None,
) -> Iterator[ToolMessage]:
    default_msg = CANCEL_MESSAGE if cancelled else SYNTHETIC_TOOL_RESULT_PLACEHOLDER
    content = message if message is not None else default_msg

    for call in tool_calls:
        call_id = str(call.get("id") or "")
        if call_id not in completed_tool_ids:
            yield ToolMessage(
                content=content,
                tool_call_id=call_id,
                status="error",
                additional_kwargs={"is_error": True, "synthetic_repair": True},
            )
