from __future__ import annotations

import logging
import uuid as uuid_module
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import Any, Literal

logger = logging.getLogger(__name__)

QueuePriority = Literal["now", "next", "later"]

PRIORITY_ORDER: dict[str, int] = {"now": 0, "next": 1, "later": 2}


@dataclass(frozen=True)
class QueuedCommand:
    value: str
    mode: str
    priority: QueuePriority | None = None
    uuid: str = field(default_factory=lambda: str(uuid_module.uuid4()))
    agent_id: str | None = None
    skip_slash_commands: bool = False
    is_meta: bool = False
    content_blocks: tuple[dict[str, Any], ...] = ()


def _priority(command: QueuedCommand) -> int:
    return PRIORITY_ORDER[command.priority or "next"]


def is_slash_command(command: QueuedCommand) -> bool:
    return command.value.strip().startswith("/") and not command.skip_slash_commands


class CommandQueue:
    def __init__(self) -> None:
        self._commands: list[QueuedCommand] = []
        self._subscribers: list[Callable[[], None]] = []

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._subscribers.append(listener)

        def unsubscribe() -> None:
            if listener in self._subscribers:
                self._subscribers.remove(listener)

        return unsubscribe

    def _notify(self) -> None:
        for listener in tuple(self._subscribers):
            listener()

    def __len__(self) -> int:
        return len(self._commands)

    def has_commands(self) -> bool:
        return bool(self._commands)

    def snapshot(self) -> tuple[QueuedCommand, ...]:
        return tuple(self._commands)

    def enqueue(self, command: QueuedCommand) -> None:
        self._commands.append(replace(command, priority=command.priority or "next"))
        self._notify()

    def enqueue_pending_notification(self, command: QueuedCommand) -> None:
        self._commands.append(replace(command, priority=command.priority or "later"))
        self._notify()

    def _best(self, filter: Callable[[QueuedCommand], bool] | None) -> int:
        best_index, best_priority = -1, len(PRIORITY_ORDER)
        for index, command in enumerate(self._commands):
            if filter is not None and not filter(command):
                continue
            if _priority(command) < best_priority:
                best_index, best_priority = index, _priority(command)
        return best_index

    def dequeue(self, filter: Callable[[QueuedCommand], bool] | None = None) -> QueuedCommand | None:
        index = self._best(filter)
        if index == -1:
            return None
        command = self._commands.pop(index)
        self._notify()
        return command

    def peek(self, filter: Callable[[QueuedCommand], bool] | None = None) -> QueuedCommand | None:
        index = self._best(filter)
        return None if index == -1 else self._commands[index]

    def dequeue_all_matching(self, predicate: Callable[[QueuedCommand], bool]) -> list[QueuedCommand]:
        matched = [c for c in self._commands if predicate(c)]
        if matched:
            self._commands = [c for c in self._commands if not predicate(c)]
            self._notify()
        return matched

    def remove(self, commands: Iterable[QueuedCommand]) -> None:
        doomed = {id(c) for c in commands}
        before = len(self._commands)
        self._commands = [c for c in self._commands if id(c) not in doomed]
        if len(self._commands) != before:
            self._notify()

    def get_commands_by_max_priority(self, max_priority: QueuePriority) -> list[QueuedCommand]:
        threshold = PRIORITY_ORDER[max_priority]
        return [c for c in self._commands if _priority(c) <= threshold]


__all__ = ["PRIORITY_ORDER", "CommandQueue", "QueuePriority", "QueuedCommand", "is_slash_command"]
