from __future__ import annotations

from collections.abc import Sequence

from app.components.design_system.dialog import Cancelled, DialogIO, select
from app.components.validation_errors_list import render_validation_errors
from app.utils.settings.validation import ValidationError

TITLE = "Settings Error"
SKIPPED_ENTIRELY = "Files with errors are skipped entirely, not just the invalid settings."
EXIT = "Exit and fix manually"
CONTINUE = "Continue without these settings"


async def invalid_settings_dialog(io: DialogIO, settings_errors: Sequence[ValidationError]) -> bool:
    lines = [TITLE, "", *render_validation_errors(settings_errors), SKIPPED_ENTIRELY, ""]
    picked = await select(io, lines, [EXIT, CONTINUE], "exit")
    return not isinstance(picked, Cancelled) and picked == 1


__all__ = ["CONTINUE", "EXIT", "SKIPPED_ENTIRELY", "TITLE", "invalid_settings_dialog"]
