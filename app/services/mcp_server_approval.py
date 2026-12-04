from __future__ import annotations

from app.components.design_system.dialog import DialogIO
from app.components.mcp_server_approval_dialog import mcp_server_approval_dialog
from app.components.mcp_server_multiselect_dialog import mcp_server_multiselect_dialog
from app.services.mcp.config import get_mcp_configs_by_scope, get_project_mcp_server_status
from app.utils.settings.settings import SettingsLocations


def pending_project_servers(locations: SettingsLocations) -> list[str]:
    servers, _ = get_mcp_configs_by_scope("project", locations.project_root, locations)
    return [name for name in servers
            if get_project_mcp_server_status(name, locations, is_non_interactive_session=False) == "pending"]


async def handle_mcpjson_server_approvals(io: DialogIO, locations: SettingsLocations) -> None:
    pending = pending_project_servers(locations)
    if not pending:
        return
    if len(pending) == 1:
        await mcp_server_approval_dialog(io, pending[0], locations)
    else:
        await mcp_server_multiselect_dialog(io, pending, locations)


__all__ = ["handle_mcpjson_server_approvals", "pending_project_servers"]
