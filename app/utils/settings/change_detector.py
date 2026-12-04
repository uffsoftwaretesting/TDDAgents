from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from app.types.permissions import PermissionRuleSource
from app.utils.debug import log_for_debugging
from app.utils.settings.internal_writes import clear_internal_writes, consume_internal_write
from app.utils.settings.settings import (
    MANAGED_DROP_IN_DIRNAME,
    SETTING_SOURCES,
    SettingsLocations,
    settings_file_path_for_source,
)

logger = logging.getLogger("TDDOrchestrator.Settings")

FILE_STABILITY_THRESHOLD_MS = 1000
FILE_STABILITY_POLL_INTERVAL_MS = 500
INTERNAL_WRITE_WINDOW_MS = 5000
DELETION_GRACE_MS = FILE_STABILITY_THRESHOLD_MS + FILE_STABILITY_POLL_INTERVAL_MS + 200

SettingsListener = Callable[[PermissionRuleSource], None]
ConfigChangeHooks = Callable[[str, str], Awaitable[Sequence[Any]]]

CONFIG_CHANGE_SOURCE: dict[PermissionRuleSource, str] = {
    PermissionRuleSource.USER_SETTINGS: "user_settings",
    PermissionRuleSource.PROJECT_SETTINGS: "project_settings",
    PermissionRuleSource.LOCAL_SETTINGS: "local_settings",
    PermissionRuleSource.FLAG_SETTINGS: "policy_settings",
    PermissionRuleSource.POLICY_SETTINGS: "policy_settings",
}

FileIdentity = tuple[int, int, int]


def setting_source_to_config_change_source(source: PermissionRuleSource) -> str:
    return CONFIG_CHANGE_SOURCE[source]


def file_identity(path: str) -> FileIdentity | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not os.path.isfile(path):
        return None
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def _resolved(path: Path) -> str:
    return str(path.resolve())


class SettingsChangeDetector:
    def __init__(
        self,
        locations: SettingsLocations,
        *,
        config_change_hooks: ConfigChangeHooks | None = None,
        stability_threshold_ms: int | None = None,
        poll_interval_ms: int | None = None,
        deletion_grace_ms: int | None = None,
    ) -> None:
        self.locations = locations
        self.config_change_hooks = config_change_hooks
        self.stability_threshold_ms = (
            stability_threshold_ms if stability_threshold_ms is not None else FILE_STABILITY_THRESHOLD_MS)
        self.poll_interval_ms = poll_interval_ms if poll_interval_ms is not None else FILE_STABILITY_POLL_INTERVAL_MS
        self.deletion_grace_ms = deletion_grace_ms if deletion_grace_ms is not None else DELETION_GRACE_MS
        self.initialized = False
        self.disposed = False
        self.dirs: list[str] = []
        self.settings_files: set[str] = set()
        self.drop_in_dir: str | None = None
        self._listeners: list[SettingsListener] = []
        self._confirmed: dict[str, FileIdentity | None] = {}
        self._pending: dict[str, tuple[FileIdentity | None, float]] = {}
        self._pending_deletions: dict[str, asyncio.TimerHandle] = {}
        self._poll_task: asyncio.Task[None] | None = None
        self._work: set[asyncio.Task[None]] = set()

    async def initialize(self) -> None:
        if self.initialized or self.disposed:
            return
        self.initialized = True
        self.dirs, self.settings_files, self.drop_in_dir = self.get_watch_targets()
        if not self.dirs:
            return
        drop_in = f" and drop-in directory {self.drop_in_dir}" if self.drop_in_dir else ""
        log_for_debugging(f"Watching for changes in setting files {', '.join(sorted(self.settings_files))}...{drop_in}")
        self._confirmed = {path: file_identity(path) for path in self._watched_paths()}
        self._poll_task = asyncio.ensure_future(self._poll_loop())

    async def dispose(self) -> None:
        self.disposed = True
        for timer in self._pending_deletions.values():
            timer.cancel()
        self._pending_deletions.clear()
        clear_internal_writes()
        self._listeners.clear()
        task, self._poll_task = self._poll_task, None
        pending = [t for t in (task, *self._work) if t is not None and not t.done()]
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    def subscribe(self, listener: SettingsListener) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def notify_change(self, source: PermissionRuleSource) -> None:
        log_for_debugging(f"Programmatic settings change notification for {source}")
        self._fan_out(source)

    def _fan_out(self, source: PermissionRuleSource) -> None:
        for listener in list(self._listeners):
            try:
                listener(source)
            except Exception as exc:
                logger.error("Settings change listener failed: %s", exc)

    def get_watch_targets(self) -> tuple[list[str], set[str], str | None]:
        dir_to_files: dict[str, set[str]] = {}
        dirs_with_files: list[str] = []
        for source in SETTING_SOURCES:
            if source == PermissionRuleSource.FLAG_SETTINGS:
                continue
            path = settings_file_path_for_source(source, self.locations)
            if path is None:
                continue
            resolved = _resolved(path)
            directory = os.path.dirname(resolved)
            dir_to_files.setdefault(directory, set()).add(resolved)
            if os.path.isfile(resolved) and directory not in dirs_with_files:
                dirs_with_files.append(directory)
        settings_files = {file for directory in dirs_with_files for file in dir_to_files[directory]}
        drop_in: str | None = None
        managed_drop_in = _resolved(self.locations.managed_dir / MANAGED_DROP_IN_DIRNAME)
        if os.path.isdir(managed_drop_in):
            dirs_with_files.append(managed_drop_in)
            drop_in = managed_drop_in
        return dirs_with_files, settings_files, drop_in

    def _watched_paths(self) -> set[str]:
        paths = set(self.settings_files)
        if self.drop_in_dir is not None:
            try:
                names = os.listdir(self.drop_in_dir)
            except OSError:
                names = []
            paths.update(os.path.join(self.drop_in_dir, name) for name in names if name.endswith(".json"))
        return paths

    def get_source_for_path(self, path: str) -> PermissionRuleSource | None:
        drop_in = _resolved(self.locations.managed_dir / MANAGED_DROP_IN_DIRNAME)
        if path.startswith(drop_in + os.sep):
            return PermissionRuleSource.POLICY_SETTINGS
        for source in SETTING_SOURCES:
            candidate = settings_file_path_for_source(source, self.locations)
            if candidate is not None and _resolved(candidate) == path:
                return source
        return None

    async def _poll_loop(self) -> None:
        while not self.disposed:
            await asyncio.sleep(self.poll_interval_ms / 1000)
            try:
                self.poll_once()
            except Exception as exc:
                logger.error("Settings watch failed: %s", exc)

    def poll_once(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        paths = self._watched_paths() | set(self._confirmed) | set(self._pending)
        for path in sorted(paths):
            current = file_identity(path)
            confirmed = self._confirmed.get(path)
            if current == confirmed:
                self._pending.pop(path, None)
                continue
            if current is None:
                self._pending.pop(path, None)
                self._confirmed[path] = None
                self.handle_delete(path)
                continue
            seen = self._pending.get(path)
            if seen is None or seen[0] != current:
                self._pending[path] = (current, now)
                continue
            if (now - seen[1]) * 1000 < self.stability_threshold_ms:
                continue
            del self._pending[path]
            self._confirmed[path] = current
            if confirmed is None:
                self.handle_add(path)
            else:
                self.handle_change(path)

    def handle_change(self, path: str) -> None:
        source = self.get_source_for_path(path)
        if source is None:
            return
        timer = self._pending_deletions.pop(path, None)
        if timer is not None:
            timer.cancel()
            log_for_debugging(f"Cancelled pending deletion of {path} — file was recreated")
        if consume_internal_write(path, INTERNAL_WRITE_WINDOW_MS):
            return
        log_for_debugging(f"Detected change to {path}")
        self._spawn(self._apply(source, path, "change"))

    def handle_add(self, path: str) -> None:
        source = self.get_source_for_path(path)
        if source is None:
            return
        timer = self._pending_deletions.pop(path, None)
        if timer is not None:
            timer.cancel()
            log_for_debugging(f"Cancelled pending deletion of {path} — file was re-added")
        self.handle_change(path)

    def handle_delete(self, path: str) -> None:
        source = self.get_source_for_path(path)
        if source is None:
            return
        log_for_debugging(f"Detected deletion of {path}")
        if path in self._pending_deletions:
            return

        def fire() -> None:
            self._pending_deletions.pop(path, None)
            self._spawn(self._apply(source, path, "deletion"))

        loop = asyncio.get_running_loop()
        self._pending_deletions[path] = loop.call_later(self.deletion_grace_ms / 1000, fire)

    async def _apply(self, source: PermissionRuleSource, path: str, what: str) -> None:
        if self.config_change_hooks is not None:
            from app.utils.hooks.hooks import has_blocking_result

            results = await self.config_change_hooks(setting_source_to_config_change_source(source), path)
            if has_blocking_result(results):
                log_for_debugging(f"ConfigChange hook blocked {what} {'to' if what == 'change' else 'of'} {path}")
                return
        if not self.disposed:
            self._fan_out(source)

    def _spawn(self, work: Awaitable[None]) -> None:
        task: asyncio.Task[None] = asyncio.ensure_future(work)
        self._work.add(task)
        task.add_done_callback(self._work.discard)

    async def settle(self) -> None:
        while self._work:
            await asyncio.gather(*list(self._work), return_exceptions=True)


__all__ = [
    "CONFIG_CHANGE_SOURCE",
    "DELETION_GRACE_MS",
    "FILE_STABILITY_POLL_INTERVAL_MS",
    "FILE_STABILITY_THRESHOLD_MS",
    "INTERNAL_WRITE_WINDOW_MS",
    "ConfigChangeHooks",
    "FileIdentity",
    "SettingsChangeDetector",
    "SettingsListener",
    "file_identity",
    "setting_source_to_config_change_source",
]
