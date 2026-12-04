from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.task import TaskStateBase


@dataclass(frozen=True)
class LocalShellTaskState(TaskStateBase):
    command: str = ""
    result: tuple[int, bool] | None = None
    completion_status_sent_in_attachment: bool = False
    shell_command: Any = None
    is_backgrounded: bool = True
    agent_id: str | None = None
    kind: str = "bash"


def is_local_shell_task(task: Any) -> bool:
    return getattr(task, "type", None) == "local_bash"
