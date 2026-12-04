from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from app.bootstrap.state import set_session_trust_accepted
from app.components.design_system.dialog import choice_hint, parse_choice, render_options
from app.utils.config import HAS_TRUST_DIALOG_ACCEPTED, check_has_trust_dialog_accepted, save_current_project_config

TITLE = "Accessing workspace:"
SAFETY_CHECK = (
    "Quick safety check: Is this a project you created or one you trust? (Like your own code, a well-known open "
    "source project, or work from your team). If not, take a moment to review what's in this folder first.")
ABILITIES = "TDDAgents'll be able to read, edit, and execute files here."
OPTIONS = ("Yes, I trust this folder", "No, exit")
PROMPT = "❯ "
ESCAPE = object()


class TrustDialogExit(Exception):
    def __init__(self, exit_code: int) -> None:
        super().__init__(f"trust dialog exited with {exit_code}")
        self.exit_code = exit_code


def render_trust_dialog(cwd: str | Path) -> str:
    return "\n".join([TITLE, "", str(cwd), "", SAFETY_CHECK, ABILITIES, "", *render_options(OPTIONS),
                      choice_hint(len(OPTIONS), "cancel")])


def accept_trust(cwd: str | Path, home: str | Path | None = None) -> None:
    if Path(home if home is not None else Path.home()).resolve() == Path(cwd).resolve():
        set_session_trust_accepted(True)
        return
    save_current_project_config(cwd, lambda current: {**current, HAS_TRUST_DIALOG_ACCEPTED: True})


def is_tddagents_workspace(cwd: str | Path) -> bool:
    from app.workspace.local import workspaces_root

    return Path(cwd).resolve().is_relative_to(workspaces_root())


async def _next_answer(io: Any, escape: asyncio.Event) -> object:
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


async def show_trust_dialog(
    io: Any, cwd: str | Path, escape: asyncio.Event, *, home: str | Path | None = None
) -> None:
    if not check_has_trust_dialog_accepted(cwd) and is_tddagents_workspace(cwd):
        accept_trust(cwd, home)
    if not check_has_trust_dialog_accepted(cwd):
        io.write(render_trust_dialog(cwd))
        while True:
            line = await _next_answer(io, escape)
            if line is None:
                raise TrustDialogExit(1)
            if line is ESCAPE:
                raise TrustDialogExit(0)
            choice = parse_choice(len(OPTIONS), str(line))
            if choice == 1:
                raise TrustDialogExit(1)
            if choice == 0:
                accept_trust(cwd, home)
                break
            io.write(f"Choose 1-{len(OPTIONS)}.")
    set_session_trust_accepted(True)


__all__ = [
    "ABILITIES",
    "OPTIONS",
    "SAFETY_CHECK",
    "TITLE",
    "TrustDialogExit",
    "accept_trust",
    "is_tddagents_workspace",
    "render_trust_dialog",
    "show_trust_dialog",
]
