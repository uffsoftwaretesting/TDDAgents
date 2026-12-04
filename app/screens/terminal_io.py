from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable, Iterable
from types import TracebackType
from typing import Any, Self

from prompt_toolkit import PromptSession
from prompt_toolkit.history import History, InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.key_binding.key_processor import KeyPressEvent
from prompt_toolkit.patch_stdout import patch_stdout

from app.bootstrap.state import flush_interaction_time
from app.history import PromptHistory
from app.ink.components.app import process_keys_in_batch
from app.utils.debug import route_terminal_logs

STATUS_REFRESH_SECONDS = 1.0


class PromptToolkitHistory(History):
    def __init__(self, history: PromptHistory) -> None:
        super().__init__()
        self._history = history

    def load_history_strings(self) -> Iterable[str]:
        return self._history.get_history()

    def store_string(self, string: str) -> None:
        self._history.add_to_history(string)


class TerminalIO:
    supports_color = True

    def __init__(self, on_interrupt: Callable[[], None], history: PromptHistory | None = None, *,
                 input: Any = None, output: Any = None) -> None:
        self._on_interrupt = on_interrupt
        bindings = KeyBindings()

        @bindings.add("escape", eager=True)
        def _escape(event: KeyPressEvent) -> None:
            self._on_interrupt()

        self._session: PromptSession[str] = PromptSession(
            key_bindings=bindings,
            history=PromptToolkitHistory(history) if history is not None else InMemoryHistory(),
            input=input, output=output)
        self._count_keystrokes()
        self._patch = patch_stdout(raw=True)
        self._restore_logs: Callable[[], None] = lambda: None
        self._status: Callable[[], str | None] = lambda: None
        self._ticker: asyncio.Task[None] | None = None

    def _count_keystrokes(self) -> None:
        processor = self._session.app.key_processor
        feed = processor.feed_multiple

        def feed_multiple(key_presses: list[Any], first: bool = False) -> None:
            process_keys_in_batch(key_presses)
            feed(key_presses, first=first)

        vars(processor)["feed_multiple"] = feed_multiple

    def set_status(self, status: Callable[[], str | None]) -> None:
        self._status = status

    def _message(self, prompt: str) -> Callable[[], str]:
        def message() -> str:
            line = self._status()
            return f"{line}\n{prompt}" if line else prompt
        return message

    async def _refresh_status(self) -> None:
        shown = self._status()
        while True:
            await asyncio.sleep(STATUS_REFRESH_SECONDS)
            flush_interaction_time()
            current = self._status()
            if current != shown:
                shown = current
                if self._session.app.is_running:
                    self._session.app.invalidate()

    def __enter__(self) -> Self:
        self._patch.__enter__()
        self._restore_logs = route_terminal_logs(sys.stderr)
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if self._ticker is not None:
            self._ticker.cancel()
            self._ticker = None
        self._restore_logs()
        self._patch.__exit__(exc_type, exc, tb)

    async def read_line(self, prompt: str) -> str | None:
        if self._ticker is None:
            self._ticker = asyncio.ensure_future(self._refresh_status())
        while True:
            try:
                line: str = await self._session.prompt_async(self._message(prompt))
                return line
            except KeyboardInterrupt:
                self._on_interrupt()
                print("(Esc, Ctrl-C or /interrupt stops the agents; /exit leaves)", flush=True)
            except EOFError:
                return None

    def write(self, text: str) -> None:
        print(text, flush=True)

    def write_raw(self, data: str) -> None:
        sys.stdout.write(data)
        sys.stdout.flush()
