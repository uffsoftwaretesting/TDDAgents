from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from app.tdd.ledger import PhaseLedger, TddPhase
from app.tdd.project_config import ProjectConfig, TestFileRules

LISTING_DEPTH = 64

EMPTY_FINGERPRINT = hashlib.sha256(b"").hexdigest()


def project_files(workspace: Any, rules: TestFileRules) -> list[str] | None:
    try:
        walker = getattr(workspace, "walk_files", None)
        if callable(walker):
            listed = [str(path) for path in walker(rules.is_excluded)]
        else:
            lister = getattr(workspace, "list_files", None)
            if not callable(lister):
                return None
            listed = [str(entry.path) for entry in lister(".", depth=LISTING_DEPTH) if not entry.is_dir]
    except Exception:
        return None
    return sorted(path for path in listed if not rules.is_excluded(path))


def _test_code(workspace: Any, config: ProjectConfig | None) -> list[tuple[str, str]] | None:
    if config is None:
        return None
    rules = config.rules
    files = project_files(workspace, rules)
    if files is None:
        return None
    contents = []
    for path in (path for path in files if rules.is_test_code(path)):
        try:
            content = str(workspace.read_file(path))
        except Exception:
            content = "\x00<unreadable>"
        contents.append((path, content))
    return contents


def fingerprint_test_files(workspace: Any, config: ProjectConfig | None) -> str | None:
    contents = _test_code(workspace, config)
    if contents is None:
        return None
    digest = hashlib.sha256()
    for path, content in contents:
        digest.update(f"{path}\x00{content}\x00".encode("utf-8", "surrogateescape"))
    return digest.hexdigest() if contents else EMPTY_FINGERPRINT


def hash_test_files(workspace: Any, config: ProjectConfig | None) -> dict[str, str] | None:
    contents = _test_code(workspace, config)
    if contents is None:
        return None
    return {path: hashlib.sha256(content.encode("utf-8", "surrogateescape")).hexdigest()
            for path, content in contents}


def context_test_file_hashes(context: Any) -> dict[str, str] | None:
    config = getattr(context.get_app_state(), "project_config", None)
    return hash_test_files(getattr(context, "workspace", None), config)


def context_test_fingerprint(context: Any) -> str | None:
    config = getattr(context.get_app_state(), "project_config", None)
    return fingerprint_test_files(getattr(context, "workspace", None), config)


def have_tests_changed(current: str | None, baseline: str | None) -> bool:
    if current is None:
        return False
    if baseline is None:
        return current != EMPTY_FINGERPRINT
    return current != baseline


def file_changed(path: str, current: Mapping[str, str] | None, baseline: Mapping[str, str] | None) -> bool:
    if current is None or baseline is None:
        return True
    return current.get(path) != baseline.get(path)


def spawn_test_hashes(spawn_ledger: PhaseLedger, context: Any) -> Mapping[str, str] | None:
    if spawn_ledger.phase == TddPhase.RED:
        return context_test_file_hashes(context)
    hashes: Mapping[str, str] | None = context.get_app_state().tdd_item_test_hashes
    return hashes


def spawn_test_baseline(spawn_ledger: PhaseLedger, context: Any) -> str | None:
    if spawn_ledger.phase == TddPhase.RED:
        return context_test_fingerprint(context)
    baseline: str | None = context.get_app_state().tdd_item_test_baseline
    return baseline
