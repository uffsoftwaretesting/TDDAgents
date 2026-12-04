from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

SHIPPED_SETTINGS = Path(__file__).resolve().parents[2] / ".tddagents" / "settings.json"

SHIPPED_SANDBOX_PROFILE = SHIPPED_SETTINGS.with_name("settings.sandbox.json")

PROJECT_SETTINGS = Path(".tddagents") / "settings.json"


def load_sandbox_profile(path: Path = SHIPPED_SANDBOX_PROFILE) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError(f"{path} is not a settings object")
    return document


def prepare_project(project_dir: Path | str, shipped_settings: Path = SHIPPED_SETTINGS) -> Path:
    root = Path(project_dir)
    root.mkdir(parents=True, exist_ok=True)
    settings = root / PROJECT_SETTINGS
    if not settings.exists() and shipped_settings.is_file():
        settings.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(shipped_settings, settings)
    return root


__all__ = ["PROJECT_SETTINGS", "SHIPPED_SANDBOX_PROFILE", "SHIPPED_SETTINGS", "load_sandbox_profile",
           "prepare_project"]
