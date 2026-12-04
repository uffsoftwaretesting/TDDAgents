from __future__ import annotations

import asyncio
import contextlib
import os
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

DEFAULT_STALE_MS = 10_000


class LockError(OSError):
    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


def get_lock_path(file: str | os.PathLike[str]) -> Path:
    return Path(f"{os.fspath(file)}.lock")


def _try_mkdir(lock_path: Path, stale_ms: int, *, allow_stale_retry: bool) -> None:
    try:
        lock_path.mkdir()
        return
    except FileExistsError:
        pass
    try:
        mtime = lock_path.stat().st_mtime
    except FileNotFoundError:
        mtime = None
    if allow_stale_retry and (mtime is None or (time.time() - mtime) * 1000 > stale_ms):
        with contextlib.suppress(FileNotFoundError):
            lock_path.rmdir()
        _try_mkdir(lock_path, stale_ms, allow_stale_retry=False)
        return
    raise LockError("Lock file is already being held", "ELOCKED")


async def lock(
    file: str | os.PathLike[str],
    *,
    stale: int = DEFAULT_STALE_MS,
    update: int | None = None,
    realpath: bool = True,
    on_compromised: Callable[[Exception], None] | None = None,
) -> Callable[[], Awaitable[None]]:
    del realpath
    lock_path = get_lock_path(file)
    _try_mkdir(lock_path, stale, allow_stale_retry=True)
    interval_s = (update if update is not None else stale / 2) / 1000

    async def refresh() -> None:
        while True:
            await asyncio.sleep(interval_s)
            try:
                os.utime(lock_path)
            except OSError as exc:
                if on_compromised is not None:
                    on_compromised(exc)
                return

    refresher = asyncio.get_running_loop().create_task(refresh())
    released = False

    async def release() -> None:
        nonlocal released
        if released:
            raise LockError("Lock is already released", "ERELEASED")
        released = True
        refresher.cancel()
        await asyncio.gather(refresher, return_exceptions=True)
        lock_path.rmdir()

    return release


__all__ = ["DEFAULT_STALE_MS", "LockError", "get_lock_path", "lock"]
