from __future__ import annotations

import os
from collections.abc import Callable

from app.tdd.project_config import PROJECT_CONFIG_FILE, parse_project_config_text, project_relative_path
from app.tool import ValidationResult

PROJECT_CONFIG_VALIDATION_ERROR_CODE = 10


def is_project_config_path(file_path: str, root: str | os.PathLike[str] | None) -> bool:
    return project_relative_path(file_path, root) == PROJECT_CONFIG_FILE


def validate_input_for_project_config_edit(
    file_path: str,
    root: str | os.PathLike[str] | None,
    original_content: str,
    get_updated_content: Callable[[], str],
) -> ValidationResult | None:
    if not is_project_config_path(file_path, root):
        return None
    before, _ = parse_project_config_text(original_content)
    if before is None:
        return None
    after, issues = parse_project_config_text(get_updated_content())
    if after is not None:
        return None
    listed = "\n".join(f"- {issue}" for issue in issues)
    return ValidationResult(
        valid=False,
        message=f"{PROJECT_CONFIG_FILE} validation failed after edit:\n{listed}",
        error_code=PROJECT_CONFIG_VALIDATION_ERROR_CODE,
    )


__all__ = [
    "PROJECT_CONFIG_VALIDATION_ERROR_CODE",
    "is_project_config_path",
    "validate_input_for_project_config_edit",
]
