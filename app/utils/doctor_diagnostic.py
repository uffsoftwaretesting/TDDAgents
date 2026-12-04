from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.constants.product import VERSION
from app.utils.ripgrep import get_ripgrep_status
from app.utils.settings.settings import MANAGED_SETTINGS_FILENAME, SettingsLocations
from app.utils.settings.types import CUSTOMIZATION_SURFACES

InstallationType = Literal["npm-global", "npm-local", "native", "package-manager", "development", "unknown"]

INSTALLATION_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True, slots=True)
class RipgrepStatus:
    working: bool
    mode: str
    system_path: str | None


@dataclass(frozen=True, slots=True)
class ConfigurationWarning:
    issue: str
    fix: str


@dataclass(frozen=True, slots=True)
class DiagnosticInfo:
    installation_type: InstallationType
    version: str
    installation_path: str
    invoked_binary: str
    ripgrep_status: RipgrepStatus
    warnings: tuple[ConfigurationWarning, ...] = field(default_factory=tuple)


def get_current_installation_type() -> InstallationType:
    return "development"


def get_invoked_binary() -> str:
    return sys.argv[0] if sys.argv and sys.argv[0] else "unknown"


def _type_name(value: Any) -> str:
    if isinstance(value, str):
        return "string"
    if isinstance(value, (int, float)):
        return "number"
    return "object"


def detect_configuration_issues(managed_dir: Path) -> list[ConfigurationWarning]:
    try:
        parsed = json.loads((managed_dir / MANAGED_SETTINGS_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(parsed, dict) or "strictPluginOnlyCustomization" not in parsed:
        return []
    value = parsed["strictPluginOnlyCustomization"]
    if isinstance(value, bool):
        return []
    surfaces = ", ".join(CUSTOMIZATION_SURFACES)
    if not isinstance(value, list):
        return [ConfigurationWarning(
            issue=("managed-settings.json: strictPluginOnlyCustomization has an invalid value (expected true or an "
                   f"array, got {_type_name(value)})"),
            fix=("The field is silently ignored (schema .catch rescues it). Set it to true, or an array of: "
                 f"{surfaces}."))]
    unknown = [v for v in value if isinstance(v, str) and v not in CUSTOMIZATION_SURFACES]
    if not unknown:
        return []
    return [ConfigurationWarning(
        issue=(f"managed-settings.json: strictPluginOnlyCustomization has {len(unknown)} value(s) this client "
               f"doesn't recognize: {', '.join(unknown)}"),
        fix=(f"These are silently ignored (forwards-compat). Known surfaces for this version: {surfaces}. Either "
             "remove them, or this client is older than the managed-settings intended."))]


def get_doctor_diagnostic(locations: SettingsLocations | None, workspace: Any) -> DiagnosticInfo:
    mode, command, working = get_ripgrep_status(workspace)
    return DiagnosticInfo(
        installation_type=get_current_installation_type(),
        version=VERSION,
        installation_path=str(INSTALLATION_ROOT),
        invoked_binary=get_invoked_binary(),
        ripgrep_status=RipgrepStatus(working=True if working is None else working, mode=mode,
                                     system_path=command if mode == "system" else None),
        warnings=tuple(detect_configuration_issues(locations.managed_dir)) if locations is not None else (),
    )


__all__ = [
    "INSTALLATION_ROOT",
    "ConfigurationWarning",
    "DiagnosticInfo",
    "InstallationType",
    "RipgrepStatus",
    "detect_configuration_issues",
    "get_current_installation_type",
    "get_doctor_diagnostic",
    "get_invoked_binary",
]
