from __future__ import annotations

import posixpath
from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from app.components.messages.assistant_text_message import is_turn_final_text
from app.components.messages.assistant_tool_use_message import render_tool_use_row
from app.components.messages.system_text_message import render_stop_hook_summary
from app.components.messages.user_tool_result_message.user_tool_result_message import tool_result_text
from app.tool import Tool, find_tool_by_name
from app.utils.attachments import attachment_of
from app.utils.collapse_read_search import (
    ReadSearchGroup,
    collapsed_summary_text,
    get_tool_search_or_read_info,
)
from app.utils.messages import StopHookSummaryMessage

RESPONSE_GUTTER = "  ⎿  "
CONTINUATION = "     "


def response_lines(text: str) -> list[str]:
    lines = text.split("\n")
    return [RESPONSE_GUTTER + lines[0], *(CONTINUATION + line for line in lines[1:])]


def _text_of(message: AIMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(str(b.get("text", "")) for b in content if isinstance(b, dict) and b.get("type") == "text")


class CollapsedReadSearchRenderer:
    def __init__(
        self, tools: Callable[[], Sequence[Tool]], context: Callable[[], Any], render: Callable[[Any], str | None],
        *, verbose: bool = False, final_text: Callable[[str], str] | None = None,
    ) -> None:
        self._tools = tools
        self._context = context
        self._render = render
        self.verbose = verbose
        self._final_text = final_text
        self.group: ReadSearchGroup | None = None
        self._shown_hint: str | None = None
        self._pending: dict[str, Any] = {}

    def running_calls(self) -> list[Any]:
        return list(self._pending.values())

    def feed(self, event: Any) -> list[str]:
        if isinstance(event, AIMessage):
            return [] if event.additional_kwargs.get("is_meta") else self._assistant(event)
        if isinstance(event, ToolMessage):
            return self._tool_result(event)
        if isinstance(event, BaseMessage):
            attachment = attachment_of(event)
            if attachment is not None or event.additional_kwargs.get("is_meta") or event.type == "system":
                if attachment is not None and attachment.get("type") == "relevant_memories" and self.group:
                    self.group.absorb_relevant_memories(attachment.get("memories") or ())
                return self._plain(event)
            if isinstance(event, HumanMessage):
                return [*self.flush(), *self._plain(event)]
        if getattr(event, "type", None) == "tool_use_summary":
            return []
        if isinstance(event, StopHookSummaryMessage):
            return [*self.flush(), *render_stop_hook_summary(event, verbose=self.verbose)]
        return [*self._close_group(), *self._plain(event)]

    def flush(self) -> list[str]:
        lines = self._close_group()
        pending, self._pending = list(self._pending.values()), {}
        for call in pending:
            row = render_tool_use_row(call, self._tools(), self._context(), verbose=self.verbose)
            if row is not None:
                lines.append(row)
        return lines

    def _close_group(self) -> list[str]:
        group, self.group, self._shown_hint = self.group, None, None
        if group is None or group.is_empty:
            return []
        if self.verbose:
            lines: list[str] = []
            for memory in group.relevant_memories:
                lines.append(f"{RESPONSE_GUTTER}Recalled {posixpath.basename(str(memory.get('path', '')))}")
                lines.extend(CONTINUATION + line for line in str(memory.get("content", "")).split("\n"))
            return lines
        summary = collapsed_summary_text(group, active=False)
        return [f"  {summary}"] if summary else []

    def _plain(self, event: Any) -> list[str]:
        text = self._render(event)
        return [text] if text is not None else []

    def _assistant(self, message: AIMessage) -> list[str]:
        lines: list[str] = []
        text = _text_of(message)
        if text.strip():
            lines.extend(self.flush())
            if self._final_text is not None and is_turn_final_text(message, text):
                lines.append(self._final_text(text))
            else:
                lines.append(f"● {text.strip()}")
        tools, context = self._tools(), self._context()
        for call in message.tool_calls:
            args = call.get("args") or {}
            info = get_tool_search_or_read_info(str(call.get("name")), args, tools, context)
            if not info.is_collapsible:
                lines.extend(self._close_group())
                self._pending[str(call.get("id"))] = call
                continue
            if self.group is None:
                self.group = ReadSearchGroup(context=context)
            self.group.add_tool_use(call, info)
            if self.verbose:
                lines.append(self._verbose_header(call, tools))
                continue
            hint = self.group.displayed_hint
            if hint is not None and hint != self._shown_hint:
                self._shown_hint = hint
                lines.extend(response_lines(hint))
        return lines

    def _verbose_header(self, call: Any, tools: Sequence[Tool]) -> str:
        name, args = str(call.get("name")), call.get("args") or {}
        tool = find_tool_by_name(tools, name)
        if tool is None:
            return f"● {name}"
        rendered = tool.render_tool_use_message(args, True)
        return f"● {tool.user_facing_name(args)}({rendered or ''})"

    def _tool_result(self, message: ToolMessage) -> list[str]:
        if self.group is None or not self.group.owns(message.tool_call_id):
            call = self._pending.pop(message.tool_call_id, None)
            lines = self._close_group()
            tools = self._tools()
            if call is not None:
                row = render_tool_use_row(call, tools, self._context(), verbose=self.verbose)
                if row is not None:
                    lines.append(row)
            text = tool_result_text(message, call, tools, verbose=self.verbose, context=self._context())
            return [*lines, *(response_lines(text) if text else [])]
        output = message.additional_kwargs.get("tool_use_result")
        self.group.absorb_result(message.tool_call_id, output)
        if not self.verbose or message.status == "error":
            return []
        index = self.group.tool_use_ids.index(message.tool_call_id)
        tool = find_tool_by_name(self._tools(), str(self.group.calls[index].get("name")))
        rendered = tool.render_tool_result_message(output, True, self._context()) if tool is not None else None
        return response_lines(rendered) if rendered else []


__all__ = ["CONTINUATION", "RESPONSE_GUTTER", "CollapsedReadSearchRenderer", "response_lines"]
