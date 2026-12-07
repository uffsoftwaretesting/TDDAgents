from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

DOCTOR_DESCRIPTION = (
    "Check the health of your TDDAgents auto-updater. Note: The workspace trust dialog is skipped and stdio "
    "servers from .mcp.json are spawned for health checks. Only use this command in directories you trust.")


class LineDialog:
    def __init__(self, inp: TextIO | None = None, out: TextIO | None = None) -> None:
        self._in = inp
        self._out = out

    def write(self, text: str) -> None:
        print(text, file=self._out or sys.stdout, flush=True)

    async def ask(self, text: str, parse: Callable[[str], Any], retry: str, cancelled: Any) -> Any:
        self.write(text)
        while True:
            line = await asyncio.to_thread((self._in or sys.stdin).readline)
            if not line:
                return cancelled
            answer = parse(line.rstrip("\n"))
            if answer is not None:
                return answer
            self.write(retry)


async def doctor_context(locations: Any, project: Path) -> tuple[Any, Any]:
    from app.cli.print import connect_mcp_servers
    from app.screens.doctor import DoctorContext
    from app.tools.agent_tool.load_agents_dir import get_agent_definitions_with_overrides, get_failed_agent_files
    from app.utils.tddagentsmd import get_memory_files
    from app.utils.plugins.plugin_loader import load_all_plugins
    from app.workspace.local import LocalWorkspace

    workspace = LocalWorkspace(project)
    manager = await connect_mcp_servers(project, locations, is_non_interactive_session=True)
    plugins = await load_all_plugins(locations)
    definitions = get_agent_definitions_with_overrides(project_dir=project)
    context = DoctorContext(
        locations=locations, workspace=workspace, tools=list(manager.tools),
        active_agents=list(definitions.values()), plugin_errors=list(plugins.errors),
        memory_files=lambda: get_memory_files(workspace),
        failed_agent_files=lambda: get_failed_agent_files(project))
    return context, manager


async def doctor_handler(locations: Any, project: Path, io: Any | None = None) -> int:
    from app.commands.doctor.doctor import call

    context, manager = await doctor_context(locations, project)
    try:
        await call(io if io is not None else LineDialog(), context)
    finally:
        await manager.aclose()
    return 0


__all__ = ["DOCTOR_DESCRIPTION", "LineDialog", "doctor_context", "doctor_handler"]
