from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import (
    Literal,
)

from langchain_core.messages import ToolMessage

from app.services.tools.tool_execution import CANCEL_MESSAGE, run_tool_use
from app.services.tools.tool_orchestration import apply_context_modifier
from app.tool import InterruptBehavior, Tool, ToolContext, find_tool_by_name
from app.utils.abort_controller import (
    AbortController,
    create_child_abort_controller,
)
from app.utils.messages import Message, ToolCall

logger = logging.getLogger(__name__)

ToolStatus = Literal["queued", "executing", "completed", "yielded"]

BASH_TOOL_NAMES = frozenset({"bash", "Bash", "bash_tool"})


@dataclass(slots=True)
class TrackedTool:
    id: str
    tool_call: ToolCall
    assistant_message: Message
    status: ToolStatus
    is_concurrency_safe: bool
    task: asyncio.Task[None] | None = None
    abort_controller: AbortController | None = None
    results: list[Message] = field(default_factory=list)
    pending_progress: list[Message] = field(default_factory=list)
    context_modifiers: list[Callable[[ToolContext], ToolContext]] = field(
        default_factory=list
    )


class StreamingToolExecutor:
    def __init__(
        self,
        tools: Sequence[Tool],
        tool_context: ToolContext,
        turn_abort_controller: AbortController | None = None,
    ) -> None:
        self.tool_definitions = tuple(tools)
        self.tool_context = tool_context
        self.turn_abort_controller = (
            turn_abort_controller
            if turn_abort_controller is not None
            else AbortController()
        )

        self.sibling_abort_controller = create_child_abort_controller(
            self.turn_abort_controller
        )

        self._tools: list[TrackedTool] = []
        self.has_errored = False
        self.errored_tool_description = ""
        self.discarded = False
        self._progress_event = asyncio.Event()

    def discard(self) -> None:
        self.discarded = True
        self._progress_event.set()

    def add_tool(self, tool_call: ToolCall, assistant_message: Message) -> None:
        call_id = str(tool_call.get("id") or "")
        tool_name = str(tool_call.get("name") or "")
        args = tool_call.get("args") or {}

        tool_def = find_tool_by_name(self.tool_definitions, tool_name)
        if tool_def is None:
            error_msg = ToolMessage(
                content=f"<tool_use_error>Error: No such tool available: {tool_name}</tool_use_error>",
                tool_call_id=call_id,
                status="error",
                additional_kwargs={"is_error": True},
            )
            self._tools.append(
                TrackedTool(
                    id=call_id,
                    tool_call=tool_call,
                    assistant_message=assistant_message,
                    status="completed",
                    is_concurrency_safe=True,
                    results=[error_msg],
                )
            )
            self._progress_event.set()
            return

        try:
            is_concurrency_safe = bool(tool_def.is_concurrency_safe(args))
        except Exception:
            is_concurrency_safe = False

        tracked = TrackedTool(
            id=call_id,
            tool_call=tool_call,
            assistant_message=assistant_message,
            status="queued",
            is_concurrency_safe=is_concurrency_safe,
        )
        self._tools.append(tracked)
        self._process_queue()

    def can_execute_tool(self, is_concurrency_safe: bool) -> bool:
        executing = [t for t in self._tools if t.status == "executing"]
        if not executing:
            return True
        return is_concurrency_safe and all(t.is_concurrency_safe for t in executing)

    def _process_queue(self) -> None:
        for tool in self._tools:
            if tool.status != "queued":
                continue

            if self.can_execute_tool(tool.is_concurrency_safe):
                tool.status = "executing"
                self.tool_context.in_flight_tool_ids.add(tool.id)
                tool.task = asyncio.create_task(self._execute_tool(tool))
            else:
                if not tool.is_concurrency_safe:
                    break

    def get_abort_reason(
        self, tool: TrackedTool
    ) -> Literal["sibling_error", "user_interrupted", "streaming_fallback"] | None:
        if self.discarded:
            return "streaming_fallback"
        if self.has_errored:
            return "sibling_error"
        if (
            self.turn_abort_controller.signal.aborted
            or self.tool_context.cancel.cancelled
        ):
            if self._abort_signal_reason() == "interrupt":
                return "user_interrupted" if self.get_tool_interrupt_behavior(tool) == "cancel" else None
            return "user_interrupted"
        return None

    def _abort_signal_reason(self) -> str | None:
        if self.turn_abort_controller.signal.aborted:
            return self.turn_abort_controller.signal.reason
        return self.tool_context.cancel.reason

    def get_tool_interrupt_behavior(self, tool: TrackedTool) -> InterruptBehavior:
        definition = find_tool_by_name(self.tool_definitions, str(tool.tool_call.get("name") or ""))
        if definition is None:
            return "block"
        try:
            return definition.interrupt_behavior()
        except Exception:
            return "block"

    def update_interruptible_state(self) -> None:
        report = self.tool_context.set_has_interruptible_tool_in_progress
        if report is None:
            return
        executing = [t for t in self._tools if t.status == "executing"]
        report(bool(executing) and all(self.get_tool_interrupt_behavior(t) == "cancel" for t in executing))

    def create_synthetic_error_message(
        self,
        tool_id: str,
        reason: Literal["sibling_error", "user_interrupted", "streaming_fallback"],
        assistant_message: Message,
    ) -> ToolMessage:
        if reason == "user_interrupted":
            return ToolMessage(
                content=CANCEL_MESSAGE,
                tool_call_id=tool_id,
                status="error",
                additional_kwargs={"is_error": True},
            )
        if reason == "streaming_fallback":
            return ToolMessage(
                content="<tool_use_error>Error: Streaming fallback - tool execution discarded</tool_use_error>",
                tool_call_id=tool_id,
                status="error",
                additional_kwargs={"is_error": True},
            )

        desc = self.errored_tool_description
        msg = (
            f"Cancelled: parallel tool call {desc} errored"
            if desc
            else "Cancelled: parallel tool call errored"
        )
        return ToolMessage(
            content=f"<tool_use_error>{msg}</tool_use_error>",
            tool_call_id=tool_id,
            status="error",
            additional_kwargs={"is_error": True},
        )

    def _get_tool_description(self, tool: TrackedTool) -> str:
        name = str(tool.tool_call.get("name") or "")
        args = tool.tool_call.get("args") or {}
        summary = args.get("command") or args.get("file_path") or args.get("pattern") or ""
        if isinstance(summary, str) and summary:
            truncated = summary[:40] + "…" if len(summary) > 40 else summary
            return f"{name}({truncated})"
        return name

    async def _execute_tool(self, tool: TrackedTool) -> None:
        self.update_interruptible_state()
        initial_abort = self.get_abort_reason(tool)
        if initial_abort:
            tool.results = [
                self.create_synthetic_error_message(
                    tool.id, initial_abort, tool.assistant_message
                )
            ]
            tool.status = "completed"
            self.update_interruptible_state()
            self.tool_context.in_flight_tool_ids.discard(tool.id)
            self._progress_event.set()
            self._process_queue()
            return

        tool_abort_controller = create_child_abort_controller(
            self.sibling_abort_controller
        )
        tool.abort_controller = tool_abort_controller

        def on_tool_abort(reason: str | None) -> None:
            if (
                reason != "sibling_error"
                and not self.turn_abort_controller.signal.aborted
                and not self.discarded
            ):
                self.turn_abort_controller.abort(reason)
                self.tool_context.cancel.cancel(reason)

        tool_abort_controller.signal.add_listener(on_tool_abort)

        messages: list[Message] = []
        context_modifiers: list[Callable[[ToolContext], ToolContext]] = []
        this_tool_errored = False

        try:
            outcome = await run_tool_use(
                tool.tool_call,
                tool.assistant_message,
                self.tool_context,
                self.tool_definitions,
            )
            msg = outcome.message
            messages.append(msg)
            messages.extend(outcome.extra_messages)

            if outcome.context_modifier is not None:
                context_modifiers.append(outcome.context_modifier.modify_context)

            is_error = getattr(msg, "status", None) == "error" or (
                isinstance(getattr(msg, "additional_kwargs", None), dict)
                and msg.additional_kwargs.get("is_error") is True
            )

            if is_error:
                this_tool_errored = True
                if str(tool.tool_call.get("name") or "") in BASH_TOOL_NAMES:
                    self.has_errored = True
                    self.errored_tool_description = self._get_tool_description(tool)
                    self.sibling_abort_controller.abort("sibling_error")

        except Exception as exc:
            this_tool_errored = True
            logger.warning("Tool execution raised unexpected exception: %s", exc)
            err_msg = ToolMessage(
                content=f"<tool_use_error>Error calling tool ({tool.tool_call.get('name')}): {exc}</tool_use_error>",
                tool_call_id=tool.id,
                status="error",
                additional_kwargs={"is_error": True},
            )
            messages.append(err_msg)
            if str(tool.tool_call.get("name") or "") in BASH_TOOL_NAMES:
                self.has_errored = True
                self.errored_tool_description = self._get_tool_description(tool)
                self.sibling_abort_controller.abort("sibling_error")

        abort_reason = self.get_abort_reason(tool)
        if abort_reason and not this_tool_errored:
            messages = [
                self.create_synthetic_error_message(
                    tool.id, abort_reason, tool.assistant_message
                )
            ]

        tool.results = messages
        tool.context_modifiers = context_modifiers
        tool.status = "completed"
        self.update_interruptible_state()
        self.tool_context.in_flight_tool_ids.discard(tool.id)

        if not tool.is_concurrency_safe and context_modifiers:
            for mod in context_modifiers:
                apply_context_modifier(self.tool_context, mod)

        self._progress_event.set()
        self._process_queue()

    def get_completed_results(self) -> Iterator[Message]:
        if self.discarded:
            return

        for tool in self._tools:
            while tool.pending_progress:
                yield tool.pending_progress.pop(0)

            if tool.status == "yielded":
                continue

            if tool.status == "completed":
                tool.status = "yielded"
                yield from tool.results
            else:
                break

    def has_unfinished_tools(self) -> bool:
        return any(t.status != "yielded" for t in self._tools)

    def has_executing_tools(self) -> bool:
        return any(t.status == "executing" for t in self._tools)

    async def get_remaining_results(self) -> AsyncIterator[Message]:
        if self.discarded:
            return

        while self.has_unfinished_tools():
            self._process_queue()

            for result in self.get_completed_results():
                yield result

            if self.has_executing_tools():
                executing_tasks = [
                    t.task
                    for t in self._tools
                    if t.status == "executing" and t.task is not None
                ]
                if executing_tasks:
                    await asyncio.wait(
                        executing_tasks,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
            elif self.has_unfinished_tools():
                await asyncio.sleep(0.001)

        for result in self.get_completed_results():
            yield result
