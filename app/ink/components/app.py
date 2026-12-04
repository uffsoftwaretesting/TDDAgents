from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from prompt_toolkit.keys import Keys

from app.bootstrap.state import update_last_interaction_time
from app.ink.parse_keypress import parse_mouse_event


def is_user_input(key_press: Any) -> bool:
    key = getattr(key_press, "key", None)
    if key == Keys.CPRResponse:
        return False
    if key == Keys.Vt100MouseEvent:
        mouse = parse_mouse_event(str(getattr(key_press, "data", "")))
        if mouse is not None and mouse.button & 0x20 and mouse.button & 0x03 == 3:
            return False
    return True


def process_keys_in_batch(key_presses: Iterable[Any]) -> None:
    if any(is_user_input(key_press) for key_press in key_presses):
        update_last_interaction_time()


__all__ = ["is_user_input", "process_keys_in_batch"]
