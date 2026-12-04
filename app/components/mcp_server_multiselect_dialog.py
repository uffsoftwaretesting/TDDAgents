from __future__ import annotations

from collections.abc import Sequence

from app.components.design_system.dialog import DialogIO, is_option_number, render_options
from app.components.mcp_server_approval_dialog import listed_servers, write_local_settings
from app.components.mcp_server_dialog_copy import MCP_SERVER_DIALOG_COPY
from app.utils.settings.settings import SettingsLocations, get_initial_settings

SUBTITLE = "Select any you wish to enable."
REJECT_ALL = object()


def multiselect_dialog_title(server_names: Sequence[str]) -> str:
    return f"{len(server_names)} new MCP servers found in .mcp.json"


def multiselect_hint(count: int) -> str:
    return f"Choose any of 1-{count} to enable, e.g. 1,3 · Enter to enable all · Esc to reject all"


def parse_selection(server_names: Sequence[str], line: str) -> list[str] | None:
    tokens = line.replace(",", " ").split()
    if not tokens:
        return list(server_names)
    if not all(is_option_number(token) and 1 <= int(token) <= len(server_names) for token in tokens):
        return None
    return [server_names[int(token) - 1] for token in dict.fromkeys(tokens)]


def on_submit(selected: Sequence[str], server_names: Sequence[str], locations: SettingsLocations) -> None:
    current = get_initial_settings(locations)
    approved = [server for server in server_names if server in selected]
    rejected = [server for server in server_names if server not in selected]
    if approved:
        enabled = listed_servers(current, "enabledMcpjsonServers")
        write_local_settings(locations, {"enabledMcpjsonServers": list(dict.fromkeys([*enabled, *approved]))})
    if rejected:
        disabled = listed_servers(current, "disabledMcpjsonServers")
        write_local_settings(locations, {"disabledMcpjsonServers": list(dict.fromkeys([*disabled, *rejected]))})


def reject_all(server_names: Sequence[str], locations: SettingsLocations) -> None:
    disabled = listed_servers(get_initial_settings(locations), "disabledMcpjsonServers")
    write_local_settings(locations, {"disabledMcpjsonServers": list(dict.fromkeys([*disabled, *server_names]))})


async def mcp_server_multiselect_dialog(
    io: DialogIO, server_names: Sequence[str], locations: SettingsLocations
) -> None:
    text = "\n".join([multiselect_dialog_title(server_names), SUBTITLE, "", MCP_SERVER_DIALOG_COPY, "",
                      *render_options(server_names), multiselect_hint(len(server_names))])
    answer = await io.ask(text, lambda line: parse_selection(server_names, line),
                          f"Choose any of 1-{len(server_names)}, e.g. 1,3.", REJECT_ALL)
    if answer is REJECT_ALL:
        reject_all(server_names, locations)
    else:
        on_submit(answer, server_names, locations)


__all__ = [
    "REJECT_ALL",
    "SUBTITLE",
    "mcp_server_multiselect_dialog",
    "multiselect_dialog_title",
    "multiselect_hint",
    "on_submit",
    "parse_selection",
    "reject_all",
]
