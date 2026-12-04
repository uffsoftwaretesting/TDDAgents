from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from app.query.transitions import Continue, Terminated, Transition
from app.state.app_state_store import AppStateStore
from app.tdd.event_log import EventLog, EventType
from app.utils.session_storage_portable import get_project_dir

logger = logging.getLogger(__name__)

EVENTS_FILE_NAME = "events.jsonl"


def events_path(session_id: str, cwd: str | Path) -> Path:
    return get_project_dir(cwd) / session_id / EVENTS_FILE_NAME


class TransitionEventRecorder:
    def __init__(self, store: AppStateStore, path: Path | None, *, session_id: str, plan_index: int) -> None:
        self.store = store
        self.path = path
        self.plan_index = plan_index
        self.log = EventLog(session_id=session_id)
        self.on_entry: Any = None
        self._turn = 1
        self._logged_done = {item.id for item in store.get().tdd_plan.items if item.completed_by is not None}

    def _plan_index(self, plan: Any) -> int:
        if not plan.items:
            return self.plan_index
        current = plan.current
        return len(plan.items) if current is None else plan.items.index(current)

    def _log_completed_items(self, plan: Any) -> None:
        for index, item in enumerate(plan.items):
            ledger = item.completed_by
            if ledger is None or item.id in self._logged_done:
                continue
            self._logged_done.add(item.id)
            self._write(self.log.record(
                EventType.PLAN_ITEM,
                turn_count=self._turn,
                phase=str(ledger.phase),
                transition_reason="completed",
                tests_written=ledger.tests_written,
                green_passed=ledger.green_passed,
                refactor_passed=ledger.refactor_passed,
                coverage=ledger.coverage,
                payload={"plan_index": index, "item_id": item.id},
            ))

    def __call__(self, event: Any) -> None:
        if not isinstance(event, (Transition, Terminated)):
            return
        app_state = self.store.get()
        self._log_completed_items(app_state.tdd_plan)
        ledger = app_state.phase_ledger
        run = app_state.last_test_run
        entry = self.log.record_transition(
            turn_count=self._turn,
            phase=str(ledger.phase),
            reason=str(event.reason),
            tests_written=ledger.tests_written,
            green_passed=ledger.green_passed,
            refactor_passed=ledger.refactor_passed,
            coverage=ledger.coverage,
            payload={
                "plan_index": self._plan_index(app_state.tdd_plan),
                "terminal": isinstance(event, Terminated),
                "test_exit_code": run.exit_code if run is not None else None,
                "test_command": run.command if run is not None else None,
            },
        )
        if event.reason == Continue.NEXT_TURN:
            self._turn += 1
        self._write(entry)

    def _write(self, entry: Any) -> None:
        if self.on_entry is not None:
            self.on_entry(entry)
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry.to_dict(), ensure_ascii=False) + "\n")
        except OSError as e:
            logger.warning("Failed to append event to %s: %s", self.path, e)


__all__ = ["EVENTS_FILE_NAME", "EventType", "TransitionEventRecorder", "events_path"]
