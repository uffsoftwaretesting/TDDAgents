from __future__ import annotations

import contextlib
import os
from pathlib import Path

from app.utils.shell.output_limits import get_max_output_length


class TaskOutput:
    def __init__(self, task_id: str, path: Path) -> None:
        self.task_id = task_id
        self.path = path
        self._output_file_redundant = False
        self._output_file_size = 0

    @property
    def output_file_redundant(self) -> bool:
        return self._output_file_redundant

    @property
    def output_file_size(self) -> int:
        return self._output_file_size

    def get_stdout(self) -> str:
        limit = get_max_output_length()
        try:
            with self.path.open("rb") as handle:
                data = handle.read(limit)
            total = os.path.getsize(self.path)
        except OSError as exc:
            return f"<bash output unavailable: {exc}>"
        self._output_file_size = total
        self._output_file_redundant = total <= len(data)
        return data.decode("utf-8", errors="replace")

    def get_stderr(self) -> str:
        return ""

    def delete_output_file(self) -> None:
        with contextlib.suppress(OSError):
            self.path.unlink()
