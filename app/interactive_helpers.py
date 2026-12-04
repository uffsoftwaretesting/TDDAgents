from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.components.invalid_settings_dialog import invalid_settings_dialog
from app.components.trust_dialog.trust_dialog import TrustDialogExit
from app.services.mcp_server_approval import handle_mcpjson_server_approvals
from app.utils.settings.all_errors import get_settings_with_all_errors, is_mcp_error
from app.utils.settings.settings import MANAGED_DIR, SettingsLocations, get_settings_with_errors

PROMPT = "❯ "
ESCAPE = object()


class SetupDialogExit(TrustDialogExit):
    ...


async def read_setup_line(io: Any, escape: asyncio.Event) -> object:
    reading = asyncio.ensure_future(io.read_line(PROMPT))
    pressed = asyncio.ensure_future(escape.wait())
    await asyncio.wait({reading, pressed}, return_when=asyncio.FIRST_COMPLETED)
    if not reading.done():
        reading.cancel()
        await asyncio.gather(reading, return_exceptions=True)
        escape.clear()
        return ESCAPE
    pressed.cancel()
    line: str | None = reading.result()
    return line


@dataclass(frozen=True, slots=True)
class SetupDialogIO:
    io: Any
    escape: asyncio.Event

    def write(self, text: str) -> None:
        self.io.write(text)

    async def ask(self, text: str, parse: Callable[[str], Any], retry: str, cancelled: Any) -> Any:
        self.io.write(text)
        while True:
            line = await read_setup_line(self.io, self.escape)
            if line is ESCAPE:
                return cancelled
            if line is None:
                raise SetupDialogExit(0)
            answer = parse(str(line))
            if answer is not None:
                return answer
            self.io.write(retry)


def setup_settings_locations(
    project: str | Path, *, home: str | Path | None = None, managed_dir: str | Path | None = None,
    settings_path: str | Path | None = None,
) -> SettingsLocations:
    return SettingsLocations(
        project_root=Path(project),
        home=Path(home) if home is not None else None,
        flag_settings_path=Path(settings_path) if settings_path is not None else None,
        managed_dir=Path(managed_dir if managed_dir is not None else MANAGED_DIR),
    )


async def show_mcpjson_server_approvals(io: Any, escape: asyncio.Event, locations: SettingsLocations) -> None:
    if not get_settings_with_all_errors(locations):
        await handle_mcpjson_server_approvals(SetupDialogIO(io, escape), locations)


async def launch_invalid_settings_dialog(io: Any, escape: asyncio.Event, locations: SettingsLocations) -> None:
    errors = [error for error in get_settings_with_errors(locations)[1] if not is_mcp_error(error)]
    if errors and not await invalid_settings_dialog(SetupDialogIO(io, escape), errors):
        raise SetupDialogExit(1)


__all__ = [
    "ESCAPE",
    "PROMPT",
    "SetupDialogExit",
    "SetupDialogIO",
    "launch_invalid_settings_dialog",
    "read_setup_line",
    "setup_settings_locations",
    "show_mcpjson_server_approvals",
]
