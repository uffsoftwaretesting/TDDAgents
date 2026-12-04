from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class EventType(StrEnum):
    TRANSITION = "transition"
    TOOL_EXECUTION = "tool_execution"
    LEDGER_CHANGE = "ledger_change"
    STOP_HOOK = "stop_hook"
    TOKEN_USAGE = "token_usage"
    PLAN_ITEM = "plan_item"
    SESSION = "session"


@dataclass(frozen=True)
class EventEntry:
    event_type: EventType
    session_id: str
    turn_count: int = 0
    phase: str = ""
    transition_reason: str | None = None
    tests_written: bool = False
    green_passed: bool = False
    refactor_passed: bool = False
    coverage: float | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["event_type"] = str(self.event_type)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EventEntry:
        d = dict(data)
        if "event_type" in d and isinstance(d["event_type"], str):
            d["event_type"] = EventType(d["event_type"])
        return cls(**d)


class EventLog:
    def __init__(self, session_id: str = "") -> None:
        self.session_id = session_id
        self._events: list[EventEntry] = []

    def __len__(self) -> int:
        return len(self._events)

    def __iter__(self) -> Iterator[EventEntry]:
        return iter(self._events)

    def append(self, event: EventEntry) -> None:
        self._events.append(event)

    def record(
        self,
        event_type: EventType,
        *,
        turn_count: int = 0,
        phase: str = "",
        transition_reason: str | None = None,
        tests_written: bool = False,
        green_passed: bool = False,
        refactor_passed: bool = False,
        coverage: float | None = None,
        payload: dict[str, Any] | None = None,
        session_id: str = "",
    ) -> EventEntry:
        entry = EventEntry(
            event_type=event_type,
            session_id=session_id or self.session_id,
            turn_count=turn_count,
            phase=phase,
            transition_reason=transition_reason,
            tests_written=tests_written,
            green_passed=green_passed,
            refactor_passed=refactor_passed,
            coverage=coverage,
            payload=dict(payload or {}),
        )
        self.append(entry)
        return entry

    def record_transition(
        self,
        *,
        turn_count: int,
        phase: str,
        reason: str,
        tests_written: bool,
        green_passed: bool,
        refactor_passed: bool = False,
        coverage: float | None = None,
        payload: dict[str, Any] | None = None,
    ) -> EventEntry:
        return self.record(
            EventType.TRANSITION,
            turn_count=turn_count,
            phase=phase,
            transition_reason=reason,
            tests_written=tests_written,
            green_passed=green_passed,
            refactor_passed=refactor_passed,
            coverage=coverage,
            payload=payload,
        )

    def filter_by_type(self, event_type: EventType) -> list[EventEntry]:
        return [e for e in self._events if e.event_type == event_type]

    def get_transitions(self) -> list[EventEntry]:
        return self.filter_by_type(EventType.TRANSITION)

    def all_events(self) -> list[EventEntry]:
        return list(self._events)

    def clear(self) -> None:
        self._events.clear()

    def export_jsonl(self, file_path: Path | str) -> int:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with open(path, "w", encoding="utf-8") as f:
            for ev in self._events:
                f.write(json.dumps(ev.to_dict(), ensure_ascii=False) + "\n")
                count += 1
        logger.debug("Exported %d events to %s", count, path)
        return count

    @classmethod
    def load_jsonl(cls, file_path: Path | str) -> EventLog:
        path = Path(file_path)
        log = cls()
        if not path.is_file():
            return log

        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line_str = line.strip()
                if not line_str:
                    continue
                data = json.loads(line_str)
                entry = EventEntry.from_dict(data)
                if not log.session_id and entry.session_id:
                    log.session_id = entry.session_id
                log.append(entry)
        return log
