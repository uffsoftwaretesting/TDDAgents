from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypeGuard

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.utils.file_history import FileHistorySnapshot
from app.utils.messages import ATTACHMENT_KEY, Message
from app.utils.session_storage import (
    UUID_KEY,
    entry_to_message,
    entry_type_of,
    load_transcript_file,
)

NO_RESPONSE_REQUESTED = "No response requested."

CONTINUATION_MESSAGE = "Continue from where you left off."

_THINKING = ("thinking", "redacted_thinking")


@dataclass(frozen=True)
class TurnInterruptionState:
    kind: Literal["none", "interrupted_prompt"]
    message: Message | None


@dataclass(frozen=True)
class DeserializeResult:
    messages: list[Message]
    turn_interruption_state: TurnInterruptionState


_NONE = TurnInterruptionState(kind="none", message=None)


def _flag(message: Message, key: str) -> bool:
    return message.additional_kwargs.get(key) is True


def _kind(message: Message) -> str | None:
    if isinstance(message.additional_kwargs.get(ATTACHMENT_KEY), Mapping):
        return "attachment"
    return entry_type_of(message)


def _assistant_blocks(message: AIMessage) -> list[dict[str, Any]]:
    content = message.content
    if isinstance(content, str):
        blocks: list[dict[str, Any]] = [{"type": "text", "text": content}] if content else []
    else:
        blocks = [{"type": "text", "text": b} if isinstance(b, str) else dict(b) for b in content]
    blocks.extend({"type": "tool_use", "id": call["id"]} for call in message.tool_calls)
    return blocks


def _tool_use_ids(message: AIMessage) -> list[str]:
    return [str(b.get("id")) for b in _assistant_blocks(message) if b.get("type") == "tool_use"]


def filter_unresolved_tool_uses(messages: list[Message]) -> list[Message]:
    tool_use_ids: set[str] = set()
    tool_result_ids: set[str] = set()
    for message in messages:
        if isinstance(message, AIMessage):
            tool_use_ids.update(_tool_use_ids(message))
        elif isinstance(message, ToolMessage):
            tool_result_ids.add(message.tool_call_id)
    unresolved = tool_use_ids - tool_result_ids
    if not unresolved:
        return messages

    def keep(message: Message) -> bool:
        if not isinstance(message, AIMessage):
            return True
        ids = _tool_use_ids(message)
        return not ids or not all(i in unresolved for i in ids)

    return [m for m in messages if keep(m)]


def filter_orphaned_thinking_only_messages(messages: list[Message]) -> list[Message]:
    ids_with_content: set[str] = set()
    for message in messages:
        if not isinstance(message, AIMessage):
            continue
        if any(b.get("type") not in _THINKING for b in _assistant_blocks(message)) and message.id:
            ids_with_content.add(message.id)

    def keep(message: Message) -> bool:
        if not isinstance(message, AIMessage):
            return True
        blocks = _assistant_blocks(message)
        if not blocks or not all(b.get("type") in _THINKING for b in blocks):
            return True
        return bool(message.id) and message.id in ids_with_content

    return [m for m in messages if keep(m)]


def _has_only_whitespace_text(blocks: list[dict[str, Any]]) -> bool:
    if not blocks:
        return False
    return all(b.get("type") == "text" and not str(b.get("text") or "").strip() for b in blocks)


def _user_blocks(content: Any) -> list[Any]:
    return [{"type": "text", "text": content}] if isinstance(content, str) else list(content)


def _is_text_block(block: Any) -> TypeGuard[dict[str, Any]]:
    return isinstance(block, dict) and block.get("type") == "text"


def _merge_user_messages(a: Message, b: Message) -> Message:
    left, right = _user_blocks(a.content), _user_blocks(b.content)
    last, first = (left[-1] if left else None), (right[0] if right else None)
    if _is_text_block(last) and _is_text_block(first):
        left = [*left[:-1], {**last, "text": f"{last.get('text', '')}\n"}]
    kwargs = dict(a.additional_kwargs)
    uuid = (b if _flag(a, "is_meta") else a).additional_kwargs.get(UUID_KEY)
    if uuid is not None:
        kwargs[UUID_KEY] = uuid
    return HumanMessage(content=[*left, *right], additional_kwargs=kwargs)


def _is_plain_user(message: Any) -> bool:
    return isinstance(message, HumanMessage) and _kind(message) == "user"


def filter_whitespace_only_assistant_messages(messages: list[Message]) -> list[Message]:
    filtered = [
        m for m in messages
        if not isinstance(m, AIMessage) or not _has_only_whitespace_text(_assistant_blocks(m))
    ]
    if len(filtered) == len(messages):
        return messages
    merged: list[Message] = []
    for message in filtered:
        if merged and _is_plain_user(message) and _is_plain_user(merged[-1]):
            merged[-1] = _merge_user_messages(merged[-1], message)
        else:
            merged.append(message)
    return merged


def _is_terminal_tool_result(message: Message, messages: Sequence[Message], index: int) -> bool:
    return False


def _detect_turn_interruption(messages: list[Message]) -> TurnInterruptionState | None:
    index = len(messages) - 1
    while index >= 0:
        candidate = messages[index]
        if _kind(candidate) != "system" and not (candidate.type == "ai" and _flag(candidate, "is_api_error_message")):
            break
        index -= 1
    if index < 0:
        return _NONE
    last = messages[index]
    kind = _kind(last)
    if kind == "attachment":
        return None
    if kind != "user":
        return _NONE
    if _flag(last, "is_meta") or _flag(last, "is_compact_summary"):
        return _NONE
    if last.type == "tool":
        return _NONE if _is_terminal_tool_result(last, messages, index) else None
    return TurnInterruptionState(kind="interrupted_prompt", message=last)


def deserialize_messages_with_interrupt_detection(messages: Sequence[Message]) -> DeserializeResult:
    filtered = list(filter_whitespace_only_assistant_messages(
        filter_orphaned_thinking_only_messages(filter_unresolved_tool_uses(list(messages)))
    ))
    detected = _detect_turn_interruption(filtered)
    if detected is not None:
        state = detected
    else:
        continuation = HumanMessage(content=CONTINUATION_MESSAGE, additional_kwargs={"is_meta": True})
        filtered.append(continuation)
        state = TurnInterruptionState(kind="interrupted_prompt", message=continuation)

    last_relevant = len(filtered) - 1
    while last_relevant >= 0 and _kind(filtered[last_relevant]) == "system":
        last_relevant -= 1
    if last_relevant >= 0 and _kind(filtered[last_relevant]) == "user":
        filtered.insert(last_relevant + 1, AIMessage(content=NO_RESPONSE_REQUESTED))
    return DeserializeResult(messages=filtered, turn_interruption_state=state)


def deserialize_messages(messages: Sequence[Message]) -> list[Message]:
    return deserialize_messages_with_interrupt_detection(messages).messages


def remove_interrupted_message(messages: Sequence[Message], interrupted: Message) -> list[Message]:
    result = list(messages)
    for index, message in enumerate(result):
        if message is interrupted:
            del result[index:index + 2]
            break
    return result


@dataclass(frozen=True)
class ConversationForResume(DeserializeResult):
    file_history_snapshots: tuple[FileHistorySnapshot, ...] = ()
    session_id: str | None = None


def load_conversation_for_resume(path: str | Path) -> ConversationForResume | None:
    if not Path(path).is_file():
        return None
    loaded = load_transcript_file(path)
    deserialized = deserialize_messages_with_interrupt_detection(
        [m for m in (entry_to_message(e) for e in loaded.chain) if m is not None])
    last_session = loaded.chain[-1].get("sessionId") if loaded.chain else None
    return ConversationForResume(
        messages=deserialized.messages,
        turn_interruption_state=deserialized.turn_interruption_state,
        file_history_snapshots=tuple(loaded.file_history_snapshots),
        session_id=last_session if isinstance(last_session, str) else None,
    )


__all__ = [
    "CONTINUATION_MESSAGE",
    "NO_RESPONSE_REQUESTED",
    "ConversationForResume",
    "DeserializeResult",
    "TurnInterruptionState",
    "deserialize_messages",
    "deserialize_messages_with_interrupt_detection",
    "filter_orphaned_thinking_only_messages",
    "filter_unresolved_tool_uses",
    "filter_whitespace_only_assistant_messages",
    "load_conversation_for_resume",
    "remove_interrupted_message",
]
