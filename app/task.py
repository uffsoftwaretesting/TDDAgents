from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from typing import Literal

TaskType = Literal[
    "local_bash", "local_agent", "remote_agent", "in_process_teammate", "local_workflow", "monitor_mcp", "dream",
]

TaskStatus = Literal["pending", "running", "completed", "failed", "killed"]

TASK_ID_PREFIXES: dict[str, str] = {
    "local_bash": "b",
    "local_agent": "a",
    "remote_agent": "r",
    "in_process_teammate": "t",
    "local_workflow": "w",
    "monitor_mcp": "m",
    "dream": "d",
}

TASK_ID_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"


def is_terminal_task_status(status: str) -> bool:
    return status in ("completed", "failed", "killed")


def generate_task_id(task_type: str) -> str:
    prefix = TASK_ID_PREFIXES.get(task_type, "x")
    return prefix + "".join(TASK_ID_ALPHABET[b % len(TASK_ID_ALPHABET)] for b in secrets.token_bytes(8))


@dataclass(frozen=True)
class TaskStateBase:
    id: str
    type: str
    status: str
    description: str
    output_file: str
    start_time: float
    tool_use_id: str | None = None
    end_time: float | None = None
    output_offset: int = 0
    notified: bool = False


def create_task_state_base(
    task_id: str,
    task_type: str,
    description: str,
    output_file: str,
    *,
    tool_use_id: str | None = None,
    now: float | None = None,
) -> TaskStateBase:
    return TaskStateBase(
        id=task_id,
        type=task_type,
        status="pending",
        description=description,
        tool_use_id=tool_use_id,
        start_time=time.time() if now is None else now,
        output_file=output_file,
    )


__all__ = [
    "TASK_ID_ALPHABET",
    "TASK_ID_PREFIXES",
    "TaskStateBase",
    "TaskStatus",
    "TaskType",
    "create_task_state_base",
    "generate_task_id",
    "is_terminal_task_status",
]
