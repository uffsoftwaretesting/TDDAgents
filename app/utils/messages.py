from __future__ import annotations

import logging
import re
import uuid as uuid_module
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.messages.tool import ToolCall

from app.constants.messages import NO_CONTENT_MESSAGE

Message = BaseMessage


def tool_calls_in(message: Message) -> tuple[ToolCall, ...]:
    calls: list[ToolCall] | None = getattr(message, "tool_calls", None)
    return tuple(calls or ())


def wrap_in_system_reminder(content: str) -> str:
    return f"<system-reminder>\n{content}\n</system-reminder>"


logger = logging.getLogger("TDDOrchestrator.Hooks")

ATTACHMENT_KEY = "attachment"


@dataclass(frozen=True, slots=True)
class HookBlockingError:
    blocking_error: str
    command: str


@dataclass(frozen=True, slots=True)
class HookAttachment:
    type: str
    hook_name: str
    tool_use_id: str
    hook_event: str
    content: str | tuple[str, ...] | None = None
    blocking_error: HookBlockingError | None = None
    message: str | None = None
    stdout: str | None = None
    stderr: str | None = None
    exit_code: int | None = None
    command: str | None = None
    duration_ms: int | None = None

    def as_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "type": self.type,
            "hookName": self.hook_name,
            "toolUseID": self.tool_use_id,
            "hookEvent": self.hook_event,
        }
        optional: dict[str, Any] = {
            "content": list(self.content) if isinstance(self.content, tuple) else self.content,
            "message": self.message,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "exitCode": self.exit_code,
            "command": self.command,
            "durationMs": self.duration_ms,
        }
        if self.blocking_error is not None:
            optional["blockingError"] = {
                "blockingError": self.blocking_error.blocking_error,
                "command": self.blocking_error.command,
            }
        data.update({k: v for k, v in optional.items() if v is not None})
        return data


def normalize_attachment_for_api(attachment: HookAttachment) -> str | None:
    kind = attachment.type
    if kind == "hook_blocking_error" and attachment.blocking_error is not None:
        return (
            f'{attachment.hook_name} hook blocking error from command: '
            f'"{attachment.blocking_error.command}": {attachment.blocking_error.blocking_error}'
        )
    if kind == "hook_success":
        if attachment.hook_event not in ("SessionStart", "UserPromptSubmit"):
            return None
        if not attachment.content:
            return None
        return f"{attachment.hook_name} hook success: {attachment.content}"
    if kind == "hook_additional_context":
        content = attachment.content
        lines = list(content) if isinstance(content, tuple) else ([content] if content else [])
        if not lines:
            return None
        return f"{attachment.hook_name} hook additional context: " + "\n".join(lines)
    if kind == "hook_stopped_continuation":
        return f"{attachment.hook_name} hook stopped continuation: {attachment.message}"
    return None


def create_attachment_message(attachment: HookAttachment) -> Message | None:
    text = normalize_attachment_for_api(attachment)
    if text is None:
        logger.info("Hook attachment %s (%s): %s", attachment.type, attachment.hook_name, attachment.as_dict())
        return None
    return HumanMessage(
        content=wrap_in_system_reminder(text),
        additional_kwargs={"is_meta": True, ATTACHMENT_KEY: attachment.as_dict()},
    )


def attachment_type_of(message: Any) -> str | None:
    kwargs = getattr(message, "additional_kwargs", None)
    if not isinstance(kwargs, Mapping):
        return None
    attachment = kwargs.get(ATTACHMENT_KEY)
    if not isinstance(attachment, Mapping):
        return None
    kind = attachment.get("type")
    return kind if isinstance(kind, str) else None


def is_hook_stopped_continuation(message: Any) -> bool:
    return attachment_type_of(message) == "hook_stopped_continuation"


def async_hook_response_messages(response: Mapping[str, Any], attachment: Mapping[str, Any]) -> tuple[Message, ...]:
    texts: list[str] = []
    system_message = response.get("systemMessage")
    if isinstance(system_message, str) and system_message:
        texts.append(system_message)
    specific = response.get("hookSpecificOutput")
    if isinstance(specific, Mapping):
        context = specific.get("additionalContext")
        if isinstance(context, str) and context:
            texts.append(context)
    return tuple(
        HumanMessage(
            content=wrap_in_system_reminder(text),
            additional_kwargs={"is_meta": True, ATTACHMENT_KEY: dict(attachment)},
        )
        for text in texts
    )


def is_attachment_message(message: Any) -> bool:
    kwargs = getattr(message, "additional_kwargs", None)
    return isinstance(kwargs, Mapping) and isinstance(kwargs.get(ATTACHMENT_KEY), Mapping)


def is_signal_attachment_message(message: Any) -> bool:
    return is_attachment_message(message) and not getattr(message, "content", None)


def count_tool_calls(messages: Sequence[Any], tool_name: str, max_count: int | None = None) -> int:
    count = 0
    for message in messages:
        if getattr(message, "type", None) == "ai" and any(
                call.get("name") == tool_name for call in getattr(message, "tool_calls", None) or ()):
            count += 1
            if max_count and count >= max_count:
                return count
    return count


def has_successful_tool_call(messages: Sequence[Any], tool_name: str) -> bool:
    latest: str | None = None
    for message in reversed(messages):
        if getattr(message, "type", None) == "ai":
            call = next((c for c in getattr(message, "tool_calls", None) or () if c.get("name") == tool_name), None)
            if call is not None:
                latest = str(call.get("id"))
                break
    if latest is None:
        return False
    for message in reversed(messages):
        if getattr(message, "type", None) == "tool" and getattr(message, "tool_call_id", None) == latest:
            return getattr(message, "status", None) != "error"
    return False


def _as_blocks(content: Any) -> list[Any]:
    if isinstance(content, list):
        return list(content)
    return [{"type": "text", "text": content}] if content else []


def _merged_content(a: Any, b: Any) -> Any:
    if isinstance(a, str) and isinstance(b, str):
        return a + b
    return [*_as_blocks(a), *_as_blocks(b)]


def _same_response_index(out: Sequence[Message], response_id: str) -> int | None:
    for index in range(len(out) - 1, -1, -1):
        previous = out[index]
        if isinstance(previous, AIMessage):
            if previous.id == response_id:
                return index
            continue
        if not isinstance(previous, ToolMessage):
            return None
    return None


def merge_split_assistant_messages(messages: Sequence[Message]) -> list[Message]:
    out: list[Message] = []
    for message in messages:
        index = _same_response_index(out, message.id) if isinstance(message, AIMessage) and message.id else None
        if index is None:
            out.append(message)
            continue
        previous = out[index]
        assert isinstance(previous, AIMessage) and isinstance(message, AIMessage)
        out[index] = previous.model_copy(update={
            "content": _merged_content(previous.content, message.content),
            "tool_calls": [*previous.tool_calls, *message.tool_calls],
        })
    return out


TOOL_RESULT_MEDIA_MOVED = "[The image from this tool result follows in the next user message.]"


def _is_media_block(block: Any) -> bool:
    return isinstance(block, dict) and block.get("type") in ("image", "image_url")


def move_tool_result_media_to_user(messages: Sequence[Message]) -> list[Message]:
    out: list[Message] = []
    pending: list[Any] = []
    for message in messages:
        if isinstance(message, ToolMessage) and isinstance(message.content, list) and any(
                _is_media_block(b) for b in message.content):
            media = [b for b in message.content if _is_media_block(b)]
            text = [b for b in message.content if not _is_media_block(b)]
            pending.extend(media)
            out.append(message.model_copy(update={"content": text or TOOL_RESULT_MEDIA_MOVED}))
            continue
        if pending and not isinstance(message, ToolMessage):
            out.append(HumanMessage(content=pending, additional_kwargs={"is_meta": True}))
            pending = []
        out.append(message)
    if pending:
        out.append(HumanMessage(content=pending, additional_kwargs={"is_meta": True}))
    return out


def reorder_attachments_for_api(messages: Sequence[Message]) -> list[Message]:
    out: list[Message] = []
    i = 0
    items = list(messages)
    while i < len(items):
        message = items[i]
        if getattr(message, "type", None) != "tool":
            out.append(message)
            i += 1
            continue
        results: list[Message] = []
        held: list[Message] = []
        while i < len(items) and (
            getattr(items[i], "type", None) == "tool" or is_attachment_message(items[i])
        ):
            (results if getattr(items[i], "type", None) == "tool" else held).append(items[i])
            i += 1
        out.extend(results)
        out.extend(held)
    return out


SYNTHETIC_TOOL_RESULT_PLACEHOLDER = "[Tool result missing due to internal error]"
TOOL_USE_INTERRUPTED = "[Tool use interrupted]"
ORPHANED_TOOL_RESULT_REMOVED = "[Orphaned tool result removed due to conversation resume]"


def _call_ids(message: Any) -> list[str]:
    if not isinstance(message, AIMessage):
        return []
    return [str(call.get("id")) for call in message.tool_calls if call.get("id")]


def hoist_tool_results(messages: Sequence[Message]) -> list[Message]:
    out: list[Message] = []
    items = list(messages)
    i = 0
    while i < len(items):
        message = items[i]
        out.append(message)
        i += 1
        ids = set(_call_ids(message))
        if not ids:
            continue
        results: list[Message] = []
        others: list[Message] = []
        while i < len(items) and not isinstance(items[i], AIMessage):
            following = items[i]
            if isinstance(following, ToolMessage) and following.tool_call_id in ids:
                results.append(following)
            else:
                others.append(following)
            i += 1
        out.extend(results)
        out.extend(others)
    return out


def _without_tool_use_blocks(content: Any, dropped: set[str]) -> Any:
    if not isinstance(content, list):
        return content
    return [b for b in content
            if not (isinstance(b, Mapping) and b.get("type") == "tool_use" and b.get("id") in dropped)]


def _is_empty(content: Any) -> bool:
    return not content if not isinstance(content, list) else not [b for b in content if b]


def _synthetic_result(call_id: str) -> ToolMessage:
    return ToolMessage(content=SYNTHETIC_TOOL_RESULT_PLACEHOLDER, tool_call_id=call_id, status="error",
                       additional_kwargs={"is_error": True, "synthetic_repair": True})


def ensure_tool_result_pairing(messages: Sequence[Message]) -> list[Message]:
    out: list[Message] = []
    seen_calls: set[str] = set()
    repaired = False
    items = list(messages)
    i = 0
    while i < len(items):
        message = items[i]
        i += 1
        if isinstance(message, ToolMessage):
            repaired = True
            if not out:
                out.append(HumanMessage(content=ORPHANED_TOOL_RESULT_REMOVED, additional_kwargs={"is_meta": True}))
            continue
        if not isinstance(message, AIMessage) or not message.tool_calls:
            out.append(message)
            continue
        kept = []
        dropped: set[str] = set()
        for tool_call in message.tool_calls:
            call_id = str(tool_call.get("id"))
            if call_id in seen_calls:
                dropped.add(call_id)
                continue
            seen_calls.add(call_id)
            kept.append(tool_call)
        if dropped:
            repaired = True
            content = _without_tool_use_blocks(message.content, dropped)
            if not kept and _is_empty(content):
                content = TOOL_USE_INTERRUPTED
            message = message.model_copy(update={"content": content, "tool_calls": kept})
        out.append(message)
        wanted = [str(c.get("id")) for c in kept]
        results: dict[str, ToolMessage] = {}
        while i < len(items) and isinstance(items[i], ToolMessage):
            result = items[i]
            assert isinstance(result, ToolMessage)
            i += 1
            if result.tool_call_id in wanted and result.tool_call_id not in results:
                results[result.tool_call_id] = result
            else:
                repaired = True
        missing = [cid for cid in wanted if cid not in results]
        if missing:
            repaired = True
        out.extend(_synthetic_result(cid) for cid in missing)
        out.extend(results[cid] for cid in wanted if cid in results)
    if repaired:
        logger.debug("ensure_tool_result_pairing: repaired the tool_use/tool_result pairing of the request")
        return out
    return list(messages)


def create_assistant_api_error_message(
    content: str, *, error: str | None = None, error_details: str | None = None,
) -> AIMessage:
    flags: dict[str, Any] = {"is_api_error_message": True}
    if error is not None:
        flags["api_error"] = error
    if error_details is not None:
        flags["error_details"] = error_details
    return AIMessage(content=content if content != "" else NO_CONTENT_MESSAGE, additional_kwargs=flags)


def normalize_messages_for_api(messages: Sequence[Message]) -> list[Message]:
    sendable = [m for m in messages if not is_synthetic_api_error_message(m)]
    return reorder_attachments_for_api(hoist_tool_results(merge_split_assistant_messages(sendable)))


def is_synthetic_api_error_message(message: Message) -> bool:
    kwargs = getattr(message, "additional_kwargs", None)
    return message.type == "ai" and isinstance(kwargs, dict) and kwargs.get("is_api_error_message") is True


def messages_for(attachments: Sequence[HookAttachment]) -> tuple[Message, ...]:
    out: list[Message] = []
    for attachment in attachments:
        message = create_attachment_message(attachment)
        if message is not None:
            out.append(message)
    return tuple(out)


__all__ = [
    "ATTACHMENT_KEY",
    "INTERRUPT_MESSAGE",
    "INTERRUPT_MESSAGE_FOR_TOOL_USE",
    "HookAttachment",
    "HookBlockingError",
    "Message",
    "StopHookInfo",
    "StopHookSummaryMessage",
    "ToolCall",
    "ToolUseSummaryMessage",
    "async_hook_response_messages",
    "attachment_type_of",
    "create_assistant_api_error_message",
    "create_attachment_message",
    "create_stop_hook_summary_message",
    "create_tool_use_summary_message",
    "create_user_interruption_message",
    "extract_tag",
    "is_attachment_message",
    "is_hook_stopped_continuation",
    "is_synthetic_api_error_message",
    "messages_for",
    "normalize_attachment_for_api",
    "reorder_attachments_for_api",
    "tool_calls_in",
    "wrap_in_system_reminder",
]


@dataclass(frozen=True, slots=True)
class ToolUseSummaryMessage:
    summary: str
    preceding_tool_use_ids: tuple[str, ...]
    uuid: str
    timestamp: str
    type: str = "tool_use_summary"


def create_tool_use_summary_message(summary: str, preceding_tool_use_ids: Sequence[str]) -> ToolUseSummaryMessage:
    return ToolUseSummaryMessage(summary=summary, preceding_tool_use_ids=tuple(preceding_tool_use_ids),
                                 uuid=str(uuid_module.uuid4()), timestamp=datetime.now(UTC).isoformat())


@dataclass(frozen=True, slots=True)
class StopHookInfo:
    command: str
    prompt_text: str | None = None
    duration_ms: int | None = None


@dataclass(frozen=True, slots=True)
class StopHookSummaryMessage:
    hook_count: int
    hook_infos: tuple[StopHookInfo, ...]
    hook_errors: tuple[str, ...]
    prevented_continuation: bool
    stop_reason: str | None
    has_output: bool
    level: str
    uuid: str
    timestamp: str
    tool_use_id: str | None = None
    hook_label: str | None = None
    total_duration_ms: int | None = None
    type: str = "system"
    subtype: str = "stop_hook_summary"


def create_stop_hook_summary_message(
    hook_count: int, hook_infos: Sequence[StopHookInfo], hook_errors: Sequence[str], prevented_continuation: bool,
    stop_reason: str | None, has_output: bool, level: str, tool_use_id: str | None = None,
    hook_label: str | None = None, total_duration_ms: int | None = None,
) -> StopHookSummaryMessage:
    return StopHookSummaryMessage(
        hook_count=hook_count, hook_infos=tuple(hook_infos), hook_errors=tuple(hook_errors),
        prevented_continuation=prevented_continuation, stop_reason=stop_reason, has_output=has_output, level=level,
        uuid=str(uuid_module.uuid4()), timestamp=datetime.now(UTC).isoformat(), tool_use_id=tool_use_id,
        hook_label=hook_label, total_duration_ms=total_duration_ms)


INTERRUPT_MESSAGE = "[Request interrupted by user]"
INTERRUPT_MESSAGE_FOR_TOOL_USE = "[Request interrupted by user for tool use]"


def extract_tag(html: str, tag_name: str) -> str | None:
    if not html.strip() or not tag_name.strip():
        return None
    escaped = re.escape(tag_name)
    pattern = re.compile(rf"<{escaped}(?:\s+[^>]*)?>([\s\S]*?)</{escaped}>", re.IGNORECASE)
    opening = re.compile(rf"<{escaped}(?:\s+[^>]*?)?>", re.IGNORECASE)
    closing = re.compile(rf"</{escaped}>", re.IGNORECASE)
    last_index = 0
    for match in pattern.finditer(html):
        before = html[last_index:match.start()]
        depth = len(opening.findall(before)) - len(closing.findall(before))
        if depth == 0 and match.group(1):
            return match.group(1)
        last_index = match.end()
    return None


def create_user_interruption_message(*, tool_use: bool = False) -> HumanMessage:
    text = INTERRUPT_MESSAGE_FOR_TOOL_USE if tool_use else INTERRUPT_MESSAGE
    return HumanMessage(content=[{"type": "text", "text": text}])


REJECT_MESSAGE = (
    "The user doesn't want to proceed with this tool use. The tool use was rejected (eg. if it was a file edit, "
    "the new_string was NOT written to the file). STOP what you are doing and wait for the user to tell you how "
    "to proceed."
)
REJECT_MESSAGE_WITH_REASON_PREFIX = (
    "The user doesn't want to proceed with this tool use. The tool use was rejected (eg. if it was a file edit, "
    "the new_string was NOT written to the file). To tell you how to proceed, the user said:\n"
)

DENIAL_WORKAROUND_GUIDANCE = (
    "IMPORTANT: You *may* attempt to accomplish this action using other tools that might naturally be used "
    "to accomplish this goal, e.g. using head instead of cat. But you *should not* attempt to work around "
    "this denial in malicious ways, e.g. do not use your ability to run tests to execute non-test actions. "
    "You should only try to work around this restriction in reasonable ways that do not attempt to bypass "
    "the intent behind this denial. If you believe this capability is essential to complete the user's "
    "request, STOP and explain to the user what you were trying to do and why you need this permission. "
    "Let the user decide how to proceed."
)


def auto_reject_message(tool_name: str) -> str:
    return f"Permission to use {tool_name} has been denied. {DENIAL_WORKAROUND_GUIDANCE}"


def dont_ask_reject_message(tool_name: str) -> str:
    return (
        f"Permission to use {tool_name} has been denied because the agent is running in don't ask mode. "
        f"{DENIAL_WORKAROUND_GUIDANCE}"
    )
