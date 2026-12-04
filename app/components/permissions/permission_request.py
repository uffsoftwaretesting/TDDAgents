from __future__ import annotations

from typing import Any

from app.components.permissions.bash_permission_request.bash_permission_request import (
    bash_permission_request,
)
from app.components.permissions.enter_plan_mode_permission_request.enter_plan_mode_permission_request import (
    enter_plan_mode_permission_request,
)
from app.components.permissions.fallback_permission_request.fallback_permission_request import (
    fallback_permission_request,
)
from app.components.permissions.file_edit_permission_request.file_edit_permission_request import (
    file_edit_permission_request,
)
from app.components.permissions.file_write_permission_request.file_write_permission_request import (
    file_write_permission_request,
)
from app.components.permissions.filesystem_permission_request.filesystem_permission_request import (
    filesystem_permission_request,
)
from app.components.permissions.permission_dialog import PermissionDialog
from app.components.permissions.skill_permission_request.skill_permission_request import (
    skill_permission_request,
)
from app.components.permissions.web_fetch_permission_request.web_fetch_permission_request import (
    web_fetch_permission_request,
)
from app.types.permissions import PermissionResult

FILESYSTEM_TOOL_NAMES = frozenset({"ReadFile", "Glob", "Grep"})


def permission_dialog(
    tool: Any, input_args: dict[str, Any], result: PermissionResult, context: Any
) -> PermissionDialog:
    name = tool.name
    if name == "Bash":
        return bash_permission_request(tool, input_args, result)
    if name == "Edit":
        return file_edit_permission_request(input_args, context)
    if name == "WriteFile":
        return file_write_permission_request(input_args, context)
    if name == "WebFetch":
        return web_fetch_permission_request(tool, input_args, result)
    if name == "Skill":
        return skill_permission_request(input_args, result, context)
    if name == "EnterPlanMode":
        return enter_plan_mode_permission_request()
    if name in FILESYSTEM_TOOL_NAMES:
        return filesystem_permission_request(tool, input_args, result)
    return fallback_permission_request(tool, input_args, result)


def get_notification_message(tool_name: str, user_facing_name: str | None = None) -> str:
    from app.tools.enter_plan_mode_tool.enter_plan_mode_tool import ENTER_PLAN_MODE_TOOL_NAME
    from app.tools.exit_plan_mode_tool.exit_plan_mode_tool import EXIT_PLAN_MODE_TOOL_NAME

    if tool_name == EXIT_PLAN_MODE_TOOL_NAME:
        return "TDDAgents needs your approval for the plan"
    if tool_name == ENTER_PLAN_MODE_TOOL_NAME:
        return "TDDAgents wants to enter plan mode"
    name = tool_name if user_facing_name is None else user_facing_name
    if not name or not name.strip():
        return "TDDAgents needs your attention"
    return f"TDDAgents needs your permission to use {name}"
