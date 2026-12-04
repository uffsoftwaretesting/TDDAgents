from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.utils.messages import Message


def _is_assistant(message: Any) -> bool:
    return getattr(message, "type", None) == "ai"


def group_messages_by_api_round(messages: Sequence[Message]) -> list[list[Message]]:
    groups: list[list[Message]] = []
    current: list[Message] = []
    last_assistant_id: str | None = None
    for message in messages:
        if _is_assistant(message):
            message_id = getattr(message, "id", None)
            new_round = message_id is None or message_id != last_assistant_id
            if new_round and current:
                groups.append(current)
                current = [message]
            else:
                current.append(message)
            last_assistant_id = message_id
        else:
            current.append(message)
    if current:
        groups.append(current)
    return groups


__all__ = ["group_messages_by_api_round"]
