from __future__ import annotations

from typing import Any

from app.components.design_system.dialog import DialogIO
from app.components.hooks.hooks_config_menu import HooksMenuContext, run_hooks_config_menu
from app.utils.debug import log_for_debugging
from app.utils.hooks.hooks_config_snapshot import update_hooks_config_snapshot

DESCRIPTION = "View hook configurations for tool events"


def menu_context(locations: Any, tools: Any, dispatcher: Any) -> HooksMenuContext:
    return HooksMenuContext(
        locations=locations,
        tool_names=tuple(str(tool.name) for tool in tools or ()),
        session_matchers=dict(getattr(dispatcher, "session_matchers", None) or {}),
        registered_matchers=dict(getattr(dispatcher, "registered_matchers", None) or {}),
    )


async def call(io: DialogIO, context: HooksMenuContext, dispatcher: Any = None) -> str:
    if dispatcher is not None:
        update_hooks_config_snapshot(dispatcher)
        log_for_debugging("Hooks config snapshot updated from /hooks")
    return await run_hooks_config_menu(io, context)


__all__ = ["DESCRIPTION", "call", "menu_context"]
