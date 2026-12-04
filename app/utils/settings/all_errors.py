from __future__ import annotations

from typing import Literal

from app.services.mcp.config import get_mcp_configs_by_scope
from app.utils.settings.settings import SettingsLocations, get_settings_with_errors
from app.utils.settings.validation import ValidationError

MCP_ERROR_SCOPES: tuple[Literal["user", "project", "local"], ...] = ("user", "project", "local")


def get_settings_with_all_errors(locations: SettingsLocations) -> list[ValidationError]:
    _, errors = get_settings_with_errors(locations)
    all_errors = list(errors)
    for scope in MCP_ERROR_SCOPES:
        _, mcp_errors = get_mcp_configs_by_scope(scope, locations.project_root, locations)
        all_errors.extend(ValidationError(
            file=error.file, path=error.path, message=error.message, suggestion=error.suggestion,
            mcp_error_metadata={"scope": error.scope, "serverName": error.server_name, "severity": error.severity},
        ) for error in mcp_errors)
    return all_errors


def is_mcp_error(error: ValidationError) -> bool:
    return error.mcp_error_metadata is not None


__all__ = ["MCP_ERROR_SCOPES", "get_settings_with_all_errors", "is_mcp_error"]
