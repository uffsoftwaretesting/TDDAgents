from __future__ import annotations

from collections.abc import Mapping

from app.components.design_system.dialog import Cancelled, DialogIO, select
from app.utils.hooks.hooks_config_manager import HookEventMetadata
from app.utils.string_utils import plural

INFO = "ℹ"

READ_ONLY_NOTICE = (f"{INFO} This menu is read-only. To add or modify hooks, edit settings.json directly or ask "
                    "TDDAgents.")
RESTRICTED_BY_POLICY = (
    f"{INFO} Hooks Restricted by Policy",
    ("Only hooks from managed settings can run. User-defined hooks from ~/.tddagents/settings.json, "
     ".tddagents/settings.json, and .tddagents/settings.local.json are blocked."),
)


def event_option_label(name: str, count: int) -> str:
    return f"{name} ({count})" if count > 0 else name


async def select_event(
    io: DialogIO, hook_event_metadata: Mapping[str, HookEventMetadata], hooks_by_event: Mapping[str, int],
    total_hooks_count: int, restricted_by_policy: bool,
) -> str | Cancelled:
    lines = ["Hooks", f"{total_hooks_count} {plural(total_hooks_count, 'hook')} configured", ""]
    if restricted_by_policy:
        lines += [*RESTRICTED_BY_POLICY, ""]
    lines += [READ_ONLY_NOTICE, ""]
    names = list(hook_event_metadata)
    picked = await select(io, lines, [event_option_label(name, hooks_by_event.get(name, 0)) for name in names],
                          "cancel", [hook_event_metadata[name].summary for name in names])
    return picked if isinstance(picked, Cancelled) else names[picked]


__all__ = ["INFO", "READ_ONLY_NOTICE", "RESTRICTED_BY_POLICY", "event_option_label", "select_event"]
