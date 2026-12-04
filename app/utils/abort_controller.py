from __future__ import annotations

import logging
from collections.abc import Callable

from app.tool import CancelToken

logger = logging.getLogger(__name__)

AbortListener = Callable[[str | None], None]


class AbortSignal:
    __slots__ = ("_aborted", "_listeners", "_reason")

    def __init__(self) -> None:
        self._aborted: bool = False
        self._reason: str | None = None
        self._listeners: list[AbortListener] = []

    @property
    def aborted(self) -> bool:
        return self._aborted

    @property
    def reason(self) -> str | None:
        return self._reason

    def add_listener(self, listener: AbortListener) -> None:
        if self._aborted:
            try:
                listener(self._reason)
            except Exception as exc:
                logger.warning("Error in immediately invoked abort listener: %s", exc)
            return

        if listener not in self._listeners:
            self._listeners.append(listener)

    def remove_listener(self, listener: AbortListener) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def _trigger_abort(self, reason: str | None = None) -> None:
        if self._aborted:
            return

        self._aborted = True
        self._reason = reason

        listeners_copy = list(self._listeners)
        for listener in listeners_copy:
            try:
                listener(reason)
            except Exception as exc:
                logger.warning("Error in abort listener callback: %s", exc)


class AbortController:
    __slots__ = ("_signal",)

    def __init__(self) -> None:
        self._signal = AbortSignal()

    @property
    def signal(self) -> AbortSignal:
        return self._signal

    def abort(self, reason: str | None = None) -> None:
        self._signal._trigger_abort(reason)


def create_child_abort_controller(parent: AbortController) -> AbortController:
    child = AbortController()

    if parent.signal.aborted:
        child.abort(parent.signal.reason)
        return child

    def on_parent_abort(reason: str | None) -> None:
        child.abort(reason)

    parent.signal.add_listener(on_parent_abort)
    return child


def bridge_cancel_token(
    cancel_token: CancelToken, controller: AbortController | None = None
) -> tuple[CancelToken, AbortController]:
    ctrl = controller if controller is not None else AbortController()

    if cancel_token.cancelled and not ctrl.signal.aborted:
        ctrl.abort(cancel_token.reason or "token_cancelled")

    def on_abort(reason: str | None) -> None:
        cancel_token.cancel(reason)

    ctrl.signal.add_listener(on_abort)
    return cancel_token, ctrl
