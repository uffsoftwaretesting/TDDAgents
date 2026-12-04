from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from app.state.app_state_store import AppState

SetAppState = Callable[[Callable[[AppState], AppState]], None]


def update_task_state(task_id: str, set_app_state: SetAppState, updater: Callable[[Any], Any]) -> None:
    def apply(state: AppState) -> AppState:
        task = state.tasks.get(task_id)
        if task is None:
            return state
        updated = updater(task)
        if updated is task:
            return state
        return replace(state, tasks={**state.tasks, task_id: updated})

    set_app_state(apply)


def register_task(task: Any, set_app_state: SetAppState) -> None:
    from app.utils.sdk_event_queue import emit_task_started

    def register(state: AppState) -> AppState:
        if task.id not in state.tasks:
            emit_task_started(state, task)
        return replace(state, tasks={**state.tasks, task.id: task})

    set_app_state(register)


def get_running_tasks(state: AppState) -> list[Any]:
    return [task for task in state.tasks.values() if task.status == "running"]


def is_background_task(task: Any) -> bool:
    if task.status not in ("running", "pending"):
        return False
    return getattr(task, "is_backgrounded", True) is not False


__all__ = ["SetAppState", "get_running_tasks", "is_background_task", "register_task", "update_task_state"]
