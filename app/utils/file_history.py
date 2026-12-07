from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from app.bootstrap.state import SessionBootstrap
from app.utils.tool_result_storage import config_home

if TYPE_CHECKING:
    from app.state.app_state_store import AppState

logger = logging.getLogger(__name__)

MAX_SNAPSHOTS = 100

ENABLE_SDK_FILE_CHECKPOINTING_ENV = "TDDAGENTS_ENABLE_SDK_FILE_CHECKPOINTING"
DISABLE_FILE_CHECKPOINTING_ENV = "TDDAGENTS_DISABLE_FILE_CHECKPOINTING"
FILE_CHECKPOINTING_ENABLED_KEY = "fileCheckpointingEnabled"
FILE_HISTORY_DIR = "file-history"

REWIND_NOT_ENABLED_ERROR = "File rewinding is not enabled."
NO_CHECKPOINT_ERROR = "No file checkpoint found for this message."
SNAPSHOT_NOT_FOUND_ERROR = "The selected snapshot was not found"


@dataclass(frozen=True, slots=True)
class FileHistoryBackup:
    backup_file_name: str | None
    version: int
    backup_time: datetime


@dataclass(frozen=True, slots=True)
class FileHistorySnapshot:
    message_id: str
    tracked_file_backups: Mapping[str, FileHistoryBackup]
    timestamp: datetime


@dataclass(frozen=True, slots=True)
class FileHistoryState:
    snapshots: tuple[FileHistorySnapshot, ...] = ()
    tracked_files: frozenset[str] = frozenset()
    snapshot_sequence: int = 0


@dataclass(frozen=True, slots=True)
class DiffStats:
    insertions: int
    deletions: int
    files_changed: list[str] | None = None


@dataclass(frozen=True, slots=True)
class RewindFilesResult:
    can_rewind: bool
    error: str | None = None
    files_changed: list[str] | None = None
    insertions: int | None = None
    deletions: int | None = None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"canRewind": self.can_rewind}
        for key, value in (("error", self.error), ("filesChanged", self.files_changed),
                           ("insertions", self.insertions), ("deletions", self.deletions)):
            if value is not None:
                out[key] = value
        return out


class FileHistoryError(Exception):
    ...


FileHistoryUpdater = Callable[[FileHistoryState], FileHistoryState]
UpdateFileHistoryState = Callable[[FileHistoryUpdater], None]
SnapshotRecorder = Callable[[str, FileHistorySnapshot, bool], None]


def noop_update_file_history_state(updater: FileHistoryUpdater) -> None:
    ...


def update_file_history_state_for(set_app_state: Callable[[Callable[[AppState], AppState]], None]) -> (
        UpdateFileHistoryState):
    def update(updater: FileHistoryUpdater) -> None:
        def apply(prev: AppState) -> AppState:
            updated = updater(prev.file_history)
            if updated is prev.file_history:
                return prev
            return replace(prev, file_history=updated)

        set_app_state(apply)

    return update


def _is_env_truthy(name: str) -> bool:
    from app.utils.tddagentsmd import is_env_truthy

    return is_env_truthy(os.environ.get(name))


def _global_config_file_checkpointing_enabled() -> Any:
    from app.services.mcp.config import get_global_config_path

    try:
        data = json.loads(get_global_config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    return data.get(FILE_CHECKPOINTING_ENABLED_KEY, True) if isinstance(data, dict) else True


def file_history_enabled(bootstrap: SessionBootstrap) -> bool:
    if bootstrap.get_is_non_interactive_session():
        return _file_history_enabled_sdk()
    return (
        _global_config_file_checkpointing_enabled() is not False
        and not _is_env_truthy(DISABLE_FILE_CHECKPOINTING_ENV)
    )


def _file_history_enabled_sdk() -> bool:
    return _is_env_truthy(ENABLE_SDK_FILE_CHECKPOINTING_ENV) and not _is_env_truthy(DISABLE_FILE_CHECKPOINTING_ENV)


def _capture(update_file_history_state: UpdateFileHistoryState) -> FileHistoryState | None:
    captured: list[FileHistoryState] = []

    def no_op(state: FileHistoryState) -> FileHistoryState:
        captured.append(state)
        return state

    update_file_history_state(no_op)
    return captured[0] if captured else None


def _record(record: SnapshotRecorder | None, message_id: str, snapshot: FileHistorySnapshot, update: bool) -> None:
    if record is None:
        return
    try:
        record(message_id, snapshot, update)
    except Exception as error:
        logger.error("FileHistory: Failed to record snapshot: %s", error)


async def file_history_track_edit(
    update_file_history_state: UpdateFileHistoryState,
    file_path: str,
    message_id: str,
    bootstrap: SessionBootstrap,
    record: SnapshotRecorder | None = None,
) -> None:
    if not file_history_enabled(bootstrap):
        return

    tracking_path = _maybe_shorten_file_path(file_path, bootstrap)

    captured = _capture(update_file_history_state)
    if captured is None:
        return
    most_recent = captured.snapshots[-1] if captured.snapshots else None
    if most_recent is None:
        logger.error("FileHistory: Missing most recent snapshot")
        return
    if tracking_path in most_recent.tracked_file_backups:
        return

    try:
        backup = _create_backup(file_path, 1, bootstrap)
    except Exception as error:
        logger.error("%s", error)
        return

    committed: list[FileHistorySnapshot] = []

    def commit(state: FileHistoryState) -> FileHistoryState:
        last = state.snapshots[-1] if state.snapshots else None
        if last is None or tracking_path in last.tracked_file_backups:
            return state
        updated_last = replace(last, tracked_file_backups={**last.tracked_file_backups, tracking_path: backup})
        committed.append(updated_last)
        return replace(
            state,
            snapshots=(*state.snapshots[:-1], updated_last),
            tracked_files=state.tracked_files | {tracking_path},
        )

    update_file_history_state(commit)
    if committed:
        _record(record, message_id, committed[0], True)
        logger.debug("FileHistory: Tracked file modification for %s", file_path)


async def file_history_make_snapshot(
    update_file_history_state: UpdateFileHistoryState,
    message_id: str,
    bootstrap: SessionBootstrap,
    record: SnapshotRecorder | None = None,
) -> None:
    if not file_history_enabled(bootstrap):
        return

    captured = _capture(update_file_history_state)
    if captured is None:
        return

    tracked_file_backups: dict[str, FileHistoryBackup] = {}
    most_recent = captured.snapshots[-1] if captured.snapshots else None
    if most_recent is not None:
        logger.debug("FileHistory: Making snapshot for message %s", message_id)
        for tracking_path in captured.tracked_files:
            try:
                backup = _next_backup(tracking_path, most_recent, bootstrap)
            except Exception as error:
                logger.error("%s", error)
                continue
            tracked_file_backups[tracking_path] = backup

    committed: list[FileHistorySnapshot] = []

    def commit(state: FileHistoryState) -> FileHistoryState:
        last = state.snapshots[-1] if state.snapshots else None
        if last is not None:
            for tracking_path in state.tracked_files:
                if tracking_path in tracked_file_backups:
                    continue
                inherited = last.tracked_file_backups.get(tracking_path)
                if inherited is not None:
                    tracked_file_backups[tracking_path] = inherited
        new_snapshot = FileHistorySnapshot(
            message_id=message_id, tracked_file_backups=dict(tracked_file_backups), timestamp=datetime.now(UTC)
        )
        committed.append(new_snapshot)
        all_snapshots = (*state.snapshots, new_snapshot)
        return replace(
            state,
            snapshots=all_snapshots[-MAX_SNAPSHOTS:] if len(all_snapshots) > MAX_SNAPSHOTS else all_snapshots,
            snapshot_sequence=state.snapshot_sequence + 1,
        )

    update_file_history_state(commit)
    if committed:
        _record(record, message_id, committed[0], False)
        logger.debug("FileHistory: Added snapshot for %s, tracking %d files",
                     message_id, len(captured.tracked_files))


def _next_backup(tracking_path: str, most_recent: FileHistorySnapshot, bootstrap: SessionBootstrap) -> (
        FileHistoryBackup):
    file_path = _maybe_expand_file_path(tracking_path, bootstrap)
    latest_backup = most_recent.tracked_file_backups.get(tracking_path)
    next_version = latest_backup.version + 1 if latest_backup is not None else 1

    try:
        file_stats: os.stat_result | None = os.stat(file_path)
    except FileNotFoundError:
        file_stats = None

    if file_stats is None:
        logger.debug("FileHistory: Missing tracked file: %s", tracking_path)
        return FileHistoryBackup(backup_file_name=None, version=next_version, backup_time=datetime.now(UTC))

    if (
        latest_backup is not None
        and latest_backup.backup_file_name is not None
        and not check_origin_file_changed(file_path, latest_backup.backup_file_name, bootstrap, file_stats)
    ):
        return latest_backup

    return _create_backup(file_path, next_version, bootstrap)


def _find_last(state: FileHistoryState, message_id: str) -> FileHistorySnapshot | None:
    for snapshot in reversed(state.snapshots):
        if snapshot.message_id == message_id:
            return snapshot
    return None


async def file_history_rewind(
    update_file_history_state: UpdateFileHistoryState, message_id: str, bootstrap: SessionBootstrap
) -> None:
    if not file_history_enabled(bootstrap):
        return

    captured = _capture(update_file_history_state)
    if captured is None:
        return

    target = _find_last(captured, message_id)
    if target is None:
        logger.error("FileHistory: Snapshot for %s not found", message_id)
        raise FileHistoryError(SNAPSHOT_NOT_FOUND_ERROR)

    logger.debug("FileHistory: [Rewind] Rewinding to snapshot for %s", message_id)
    _apply_snapshot(captured, target, bootstrap)
    logger.debug("FileHistory: [Rewind] Finished rewinding to %s", message_id)


def file_history_can_restore(state: FileHistoryState, message_id: str, bootstrap: SessionBootstrap) -> bool:
    if not file_history_enabled(bootstrap):
        return False
    return any(snapshot.message_id == message_id for snapshot in state.snapshots)


def _target_backup_file_name(
    tracking_path: str, target: FileHistorySnapshot, state: FileHistoryState
) -> tuple[bool, str | None]:
    target_backup = target.tracked_file_backups.get(tracking_path)
    if target_backup is not None:
        return True, target_backup.backup_file_name
    return _get_backup_file_name_first_version(tracking_path, state)


async def file_history_get_diff_stats(
    state: FileHistoryState, message_id: str, bootstrap: SessionBootstrap
) -> DiffStats | None:
    if not file_history_enabled(bootstrap):
        return None

    target = _find_last(state, message_id)
    if target is None:
        return None

    files_changed: list[str] = []
    insertions = 0
    deletions = 0
    for tracking_path in state.tracked_files:
        try:
            file_path = _maybe_expand_file_path(tracking_path, bootstrap)
            found, backup_file_name = _target_backup_file_name(tracking_path, target, state)
            if not found:
                logger.error("FileHistory: Error finding the backup file to apply")
                continue
            stats = _compute_diff_stats_for_file(file_path, backup_file_name, bootstrap)
            if stats.insertions or stats.deletions or (backup_file_name is None and os.path.exists(file_path)):
                files_changed.append(file_path)
                insertions += stats.insertions
                deletions += stats.deletions
        except Exception as error:
            logger.error("%s", error)
    return DiffStats(files_changed=files_changed, insertions=insertions, deletions=deletions)


async def file_history_has_any_changes(state: FileHistoryState, message_id: str, bootstrap: SessionBootstrap) -> bool:
    if not file_history_enabled(bootstrap):
        return False

    target = _find_last(state, message_id)
    if target is None:
        return False

    for tracking_path in state.tracked_files:
        try:
            file_path = _maybe_expand_file_path(tracking_path, bootstrap)
            found, backup_file_name = _target_backup_file_name(tracking_path, target, state)
            if not found:
                continue
            if backup_file_name is None:
                if os.path.exists(file_path):
                    return True
                continue
            if check_origin_file_changed(file_path, backup_file_name, bootstrap):
                return True
        except Exception as error:
            logger.error("%s", error)
    return False


def _apply_snapshot(state: FileHistoryState, target: FileHistorySnapshot, bootstrap: SessionBootstrap) -> list[str]:
    files_changed: list[str] = []
    for tracking_path in state.tracked_files:
        try:
            file_path = _maybe_expand_file_path(tracking_path, bootstrap)
            found, backup_file_name = _target_backup_file_name(tracking_path, target, state)
            if not found:
                logger.error("FileHistory: Error finding the backup file to apply")
                continue

            if backup_file_name is None:
                try:
                    os.unlink(file_path)
                except FileNotFoundError:
                    continue
                logger.debug("FileHistory: [Rewind] Deleted %s", file_path)
                files_changed.append(file_path)
                continue

            if check_origin_file_changed(file_path, backup_file_name, bootstrap):
                _restore_backup(file_path, backup_file_name, bootstrap)
                logger.debug("FileHistory: [Rewind] Restored %s from %s", file_path, backup_file_name)
                files_changed.append(file_path)
        except Exception as error:
            logger.error("%s", error)
    return files_changed


def check_origin_file_changed(
    original_file: str,
    backup_file_name: str,
    bootstrap: SessionBootstrap,
    original_stats_hint: os.stat_result | None = None,
) -> bool:
    backup_path = _resolve_backup_path(backup_file_name, bootstrap)

    original_stats = original_stats_hint
    if original_stats is None:
        try:
            original_stats = os.stat(original_file)
        except FileNotFoundError:
            pass
        except OSError:
            return True
    try:
        backup_stats: os.stat_result | None = os.stat(backup_path)
    except FileNotFoundError:
        backup_stats = None
    except OSError:
        return True

    def contents_differ() -> bool:
        try:
            return Path(original_file).read_text(encoding="utf-8") != Path(backup_path).read_text(encoding="utf-8")
        except (OSError, ValueError):
            return True

    return _compare_stats_and_content(original_stats, backup_stats, contents_differ)


def _compare_stats_and_content(
    original_stats: os.stat_result | None,
    backup_stats: os.stat_result | None,
    compare_content: Callable[[], bool],
) -> bool:
    if (original_stats is None) != (backup_stats is None):
        return True
    if original_stats is None or backup_stats is None:
        return False
    if original_stats.st_mode != backup_stats.st_mode or original_stats.st_size != backup_stats.st_size:
        return True
    if original_stats.st_mtime_ns < backup_stats.st_mtime_ns:
        return False
    return compare_content()


def _read_text_or_none(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


def _lines(text: str) -> list[str]:
    parts = text.split("\n")
    lines = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def _compute_diff_stats_for_file(
    original_file: str, backup_file_name: str | None, bootstrap: SessionBootstrap
) -> DiffStats:
    files_changed: list[str] = []
    insertions = 0
    deletions = 0
    try:
        backup_path = _resolve_backup_path(backup_file_name, bootstrap) if backup_file_name else None
        original_content = _read_text_or_none(original_file)
        backup_content = _read_text_or_none(backup_path) if backup_path is not None else None
        if original_content is None and backup_content is None:
            return DiffStats(files_changed=files_changed, insertions=insertions, deletions=deletions)
        files_changed.append(original_file)
        before, after = _lines(original_content or ""), _lines(backup_content or "")
        for tag, i1, i2, j1, j2 in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
            if tag in ("replace", "delete"):
                deletions += i2 - i1
            if tag in ("replace", "insert"):
                insertions += j2 - j1
    except Exception as error:
        logger.error("FileHistory: Error generating diffStats: %s", error)
    return DiffStats(files_changed=files_changed, insertions=insertions, deletions=deletions)


def get_backup_file_name(file_path: str, version: int) -> str:
    file_name_hash = hashlib.sha256(file_path.encode("utf-8")).hexdigest()[:16]
    return f"{file_name_hash}@v{version}"


def get_file_history_dir(session_id: str) -> Path:
    return config_home() / FILE_HISTORY_DIR / session_id


def _resolve_backup_path(backup_file_name: str, bootstrap: SessionBootstrap, session_id: str | None = None) -> str:
    return str(get_file_history_dir(session_id or bootstrap.session_id) / backup_file_name)


def _create_backup(file_path: str | None, version: int, bootstrap: SessionBootstrap) -> FileHistoryBackup:
    if file_path is None:
        return FileHistoryBackup(backup_file_name=None, version=version, backup_time=datetime.now(UTC))

    backup_file_name = get_backup_file_name(file_path, version)
    backup_path = _resolve_backup_path(backup_file_name, bootstrap)

    try:
        src_stats = os.stat(file_path)
    except FileNotFoundError:
        return FileHistoryBackup(backup_file_name=None, version=version, backup_time=datetime.now(UTC))

    try:
        shutil.copyfile(file_path, backup_path)
    except FileNotFoundError:
        os.makedirs(os.path.dirname(backup_path), exist_ok=True)
        shutil.copyfile(file_path, backup_path)

    os.chmod(backup_path, src_stats.st_mode)
    return FileHistoryBackup(backup_file_name=backup_file_name, version=version, backup_time=datetime.now(UTC))


def _restore_backup(file_path: str, backup_file_name: str, bootstrap: SessionBootstrap) -> None:
    backup_path = _resolve_backup_path(backup_file_name, bootstrap)

    try:
        backup_stats = os.stat(backup_path)
    except FileNotFoundError:
        logger.error("FileHistory: [Rewind] Backup file not found: %s", backup_path)
        return

    try:
        shutil.copyfile(backup_path, file_path)
    except FileNotFoundError:
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        shutil.copyfile(backup_path, file_path)

    os.chmod(file_path, backup_stats.st_mode)


def _get_backup_file_name_first_version(tracking_path: str, state: FileHistoryState) -> tuple[bool, str | None]:
    for snapshot in state.snapshots:
        backup = snapshot.tracked_file_backups.get(tracking_path)
        if backup is not None and backup.version == 1:
            return True, backup.backup_file_name
    return False, None


def _maybe_shorten_file_path(file_path: str, bootstrap: SessionBootstrap) -> str:
    if not os.path.isabs(file_path):
        return file_path
    cwd = bootstrap.get_original_cwd()
    if file_path.startswith(cwd):
        return os.path.relpath(file_path, cwd)
    return file_path


def _maybe_expand_file_path(file_path: str, bootstrap: SessionBootstrap) -> str:
    if os.path.isabs(file_path):
        return file_path
    return os.path.join(bootstrap.get_original_cwd(), file_path)


def file_history_restore_state_from_log(
    file_history_snapshots: Sequence[FileHistorySnapshot],
    on_update_state: Callable[[FileHistoryState], None],
    bootstrap: SessionBootstrap,
) -> None:
    if not file_history_enabled(bootstrap):
        return
    snapshots: list[FileHistorySnapshot] = []
    tracked_files: set[str] = set()
    for snapshot in file_history_snapshots:
        tracked_file_backups: dict[str, FileHistoryBackup] = {}
        for path, backup in snapshot.tracked_file_backups.items():
            tracking_path = _maybe_shorten_file_path(path, bootstrap)
            tracked_files.add(tracking_path)
            tracked_file_backups[tracking_path] = backup
        snapshots.append(replace(snapshot, tracked_file_backups=tracked_file_backups))
    on_update_state(FileHistoryState(
        snapshots=tuple(snapshots), tracked_files=frozenset(tracked_files), snapshot_sequence=len(snapshots)
    ))


class LogOption(Protocol):
    @property
    def file_history_snapshots(self) -> Sequence[FileHistorySnapshot] | None: ...

    @property
    def messages(self) -> Sequence[Any]: ...

    @property
    def session_id(self) -> str | None:
        ...


async def copy_file_history_for_resume(
    log: LogOption, bootstrap: SessionBootstrap, record: SnapshotRecorder | None = None
) -> None:
    if not file_history_enabled(bootstrap):
        return

    file_history_snapshots = log.file_history_snapshots
    if not file_history_snapshots or len(log.messages) == 0:
        return
    previous_session_id = log.session_id
    if not previous_session_id:
        logger.error("FileHistory: Failed to copy backups on restore (no previous session id)")
        return

    session_id = bootstrap.session_id
    if previous_session_id == session_id:
        logger.debug("FileHistory: No need to copy file history for resuming with same session id: %s", session_id)
        return

    try:
        new_backup_dir = get_file_history_dir(session_id)
        new_backup_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        logger.error("%s", error)
        return

    for snapshot in file_history_snapshots:
        copy_failed = False
        for backup in snapshot.tracked_file_backups.values():
            if backup.backup_file_name is None:
                continue
            try:
                _link_backup(backup.backup_file_name, previous_session_id, new_backup_dir, bootstrap)
            except OSError:
                copy_failed = True
        if not copy_failed:
            _record(record, snapshot.message_id, snapshot, False)


def _link_backup(backup_file_name: str, previous_session_id: str, new_backup_dir: Path,
                 bootstrap: SessionBootstrap) -> None:
    old_backup_path = _resolve_backup_path(backup_file_name, bootstrap, previous_session_id)
    new_backup_path = new_backup_dir / backup_file_name
    try:
        os.link(old_backup_path, new_backup_path)
    except FileExistsError:
        return
    except FileNotFoundError:
        logger.error("FileHistory: Failed to copy backup %s on restore (backup file does not exist in %s)",
                     backup_file_name, previous_session_id)
        raise
    except OSError:
        logger.error("FileHistory: Error hard linking backup file from previous session")
        try:
            shutil.copyfile(old_backup_path, new_backup_path)
        except OSError:
            logger.error("FileHistory: Error copying over backup from previous session")
            raise
    logger.debug("FileHistory: Copied backup %s from session %s to %s",
                 backup_file_name, previous_session_id, bootstrap.session_id)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_time(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return datetime.fromtimestamp(0, tz=UTC)


def snapshot_to_json(snapshot: FileHistorySnapshot) -> dict[str, Any]:
    return {
        "messageId": snapshot.message_id,
        "trackedFileBackups": {
            path: {"backupFileName": backup.backup_file_name, "version": backup.version,
                   "backupTime": _iso(backup.backup_time)}
            for path, backup in snapshot.tracked_file_backups.items()
        },
        "timestamp": _iso(snapshot.timestamp),
    }


def snapshot_from_json(data: Any) -> FileHistorySnapshot | None:
    if not isinstance(data, Mapping) or not isinstance(data.get("messageId"), str):
        return None
    raw_backups = data.get("trackedFileBackups")
    backups: dict[str, FileHistoryBackup] = {}
    for path, raw in (raw_backups.items() if isinstance(raw_backups, Mapping) else ()):
        if not isinstance(raw, Mapping):
            continue
        name = raw.get("backupFileName")
        version = raw.get("version")
        if (name is not None and not isinstance(name, str)) or not isinstance(version, int):
            continue
        backups[str(path)] = FileHistoryBackup(
            backup_file_name=name, version=version, backup_time=_parse_time(raw.get("backupTime")))
    return FileHistorySnapshot(
        message_id=data["messageId"], tracked_file_backups=backups, timestamp=_parse_time(data.get("timestamp")))


async def handle_rewind_files(
    user_message_id: str,
    app_state: AppState,
    set_app_state: Callable[[Callable[[AppState], AppState]], None],
    dry_run: bool,
    *,
    workspace: Any = None,
) -> RewindFilesResult:
    bootstrap = app_state.bootstrap
    if not file_history_enabled(bootstrap):
        return RewindFilesResult(can_rewind=False, error=REWIND_NOT_ENABLED_ERROR)
    if not file_history_can_restore(app_state.file_history, user_message_id, bootstrap):
        return RewindFilesResult(can_rewind=False, error=NO_CHECKPOINT_ERROR)

    if dry_run:
        diff_stats = await file_history_get_diff_stats(app_state.file_history, user_message_id, bootstrap)
        return RewindFilesResult(
            can_rewind=True,
            files_changed=diff_stats.files_changed if diff_stats is not None else None,
            insertions=diff_stats.insertions if diff_stats is not None else None,
            deletions=diff_stats.deletions if diff_stats is not None else None,
        )

    try:
        await file_history_rewind(update_file_history_state_for(set_app_state), user_message_id, bootstrap)
    except Exception as error:
        return RewindFilesResult(can_rewind=False, error=f"Failed to rewind: {error}")

    from app.tdd.file_rewind import tdd_state_after_file_rewind
    from app.tdd.suite_fingerprint import fingerprint_test_files, hash_test_files

    baseline = fingerprint_test_files(workspace, app_state.project_config)
    hashes = hash_test_files(workspace, app_state.project_config)
    set_app_state(lambda state: tdd_state_after_file_rewind(state, baseline, hashes))
    return RewindFilesResult(can_rewind=True)


__all__ = [
    "DISABLE_FILE_CHECKPOINTING_ENV",
    "ENABLE_SDK_FILE_CHECKPOINTING_ENV",
    "FILE_CHECKPOINTING_ENABLED_KEY",
    "FILE_HISTORY_DIR",
    "MAX_SNAPSHOTS",
    "NO_CHECKPOINT_ERROR",
    "REWIND_NOT_ENABLED_ERROR",
    "SNAPSHOT_NOT_FOUND_ERROR",
    "DiffStats",
    "FileHistoryBackup",
    "FileHistoryError",
    "FileHistorySnapshot",
    "FileHistoryState",
    "FileHistoryUpdater",
    "LogOption",
    "RewindFilesResult",
    "SnapshotRecorder",
    "UpdateFileHistoryState",
    "check_origin_file_changed",
    "copy_file_history_for_resume",
    "file_history_can_restore",
    "file_history_enabled",
    "file_history_get_diff_stats",
    "file_history_has_any_changes",
    "file_history_make_snapshot",
    "file_history_restore_state_from_log",
    "file_history_rewind",
    "file_history_track_edit",
    "get_backup_file_name",
    "get_file_history_dir",
    "handle_rewind_files",
    "noop_update_file_history_state",
    "snapshot_from_json",
    "snapshot_to_json",
    "update_file_history_state_for",
]
