from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import Any

from app.utils.settings.all_errors import get_settings_with_all_errors
from app.utils.settings.settings import SettingsLocations
from app.utils.settings.validation import ValidationError

SETTINGS_ERRORS_NOTIFICATION_KEY = "settings-errors"
SETTINGS_ERRORS_TIMEOUT_MS = 60_000


def settings_errors_notification_text(errors: Sequence[ValidationError]) -> str:
    return f"Found {len(errors)} settings {'issue' if len(errors) == 1 else 'issues'} · /doctor for details"


def use_settings_errors(
    write: Callable[[str], None], locations: SettingsLocations | None, detector: Any = None,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[], None]:
    if locations is None:
        return lambda: None
    run_locations = locations
    shown_at: list[float | None] = [None]

    def show() -> None:
        errors = get_settings_with_all_errors(run_locations)
        now = clock()
        if not errors:
            shown_at[0] = None
            return
        last = shown_at[0]
        if last is not None and (now - last) * 1000 < SETTINGS_ERRORS_TIMEOUT_MS:
            return
        shown_at[0] = now
        write(settings_errors_notification_text(errors))

    show()
    if detector is None:
        return lambda: None
    unsubscribe: Callable[[], None] = detector.subscribe(lambda _source: show())
    return unsubscribe


__all__ = [
    "SETTINGS_ERRORS_NOTIFICATION_KEY",
    "SETTINGS_ERRORS_TIMEOUT_MS",
    "settings_errors_notification_text",
    "use_settings_errors",
]
