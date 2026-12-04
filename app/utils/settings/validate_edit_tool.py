from __future__ import annotations

from collections.abc import Callable

from app.tool import ValidationResult
from app.utils.permissions.filesystem import is_tddagents_settings_path
from app.utils.settings.settings import SettingsLocations
from app.utils.settings.validation import validate_settings_file_content

SETTINGS_VALIDATION_ERROR_CODE = 10


def validate_input_for_settings_file_edit(
    file_path: str,
    cwd: str,
    locations: SettingsLocations | None,
    original_content: str,
    get_updated_content: Callable[[], str],
) -> ValidationResult | None:
    if not is_tddagents_settings_path(file_path, cwd, locations):
        return None
    if not validate_settings_file_content(original_content).is_valid:
        return None
    after = validate_settings_file_content(get_updated_content())
    if after.is_valid:
        return None
    return ValidationResult(
        valid=False,
        message=(f"TDDAgents settings.json validation failed after edit:\n{after.error}\n\nFull schema:\n"
                 f"{after.full_schema}\nIMPORTANT: Do not update the env unless explicitly instructed to do so."),
        error_code=SETTINGS_VALIDATION_ERROR_CODE,
    )


__all__ = ["SETTINGS_VALIDATION_ERROR_CODE", "validate_input_for_settings_file_edit"]
