from __future__ import annotations

import re

CLAUDEAI_SERVER_PREFIX = "claude.ai "

_INVALID = re.compile(r"[^a-zA-Z0-9_-]")
_UNDERSCORE_RUNS = re.compile(r"_+")


def normalize_name_for_mcp(name: str) -> str:
    normalized = _INVALID.sub("_", name)
    if name.startswith(CLAUDEAI_SERVER_PREFIX):
        normalized = _UNDERSCORE_RUNS.sub("_", normalized).strip("_")
    return normalized


def mcp_info_from_string(tool_string: str) -> tuple[str, str | None] | None:
    parts = tool_string.split("__")
    if len(parts) < 2 or parts[0] != "mcp" or not parts[1]:
        return None
    tool = "__".join(parts[2:]) if len(parts) > 2 else None
    return parts[1], tool


def get_mcp_prefix(server_name: str) -> str:
    return f"mcp__{normalize_name_for_mcp(server_name)}__"


def build_mcp_tool_name(server_name: str, tool_name: str) -> str:
    return f"{get_mcp_prefix(server_name)}{normalize_name_for_mcp(tool_name)}"


def get_mcp_display_name(full_name: str, server_name: str) -> str:
    return full_name.replace(get_mcp_prefix(server_name), "", 1)


def extract_mcp_tool_display_name(user_facing_name: str) -> str:
    without_suffix = re.sub(r"\s*\(MCP\)\s*$", "", user_facing_name).strip()
    dash = without_suffix.find(" - ")
    return without_suffix[dash + 3:].strip() if dash != -1 else without_suffix


__all__ = [
    "CLAUDEAI_SERVER_PREFIX",
    "build_mcp_tool_name",
    "extract_mcp_tool_display_name",
    "get_mcp_display_name",
    "get_mcp_prefix",
    "mcp_info_from_string",
    "normalize_name_for_mcp",
]
