from __future__ import annotations

from functools import partial
from typing import Any

from app.types.permissions import PermissionRuleSource
from app.utils.hooks.async_hook_registry import AsyncHookRegistry
from app.utils.hooks.exec_agent_hook import (
    AgentHookRunner,
    build_agent_hook_runner,
    exec_agent_hook,
)
from app.utils.hooks.exec_http_hook import (
    exec_http_hook,
    http_hook_policy_from_settings,
)
from app.utils.hooks.exec_prompt_hook import (
    PromptModelCaller,
    build_prompt_model_caller,
    exec_prompt_hook,
)
from app.utils.hooks.hooks import HookDispatcher
from app.utils.hooks.hooks_config_snapshot import capture_hooks_config_snapshot
from app.utils.settings.settings import (
    SettingsLocations,
    get_settings_for_source,
    load_settings,
)


async def _exec_http_hook_with_current_policy(
    hook: Any, hook_event: str, json_input: str, signal: Any, *, locations: SettingsLocations, transport: Any
) -> Any:
    policy_settings = get_settings_for_source(PermissionRuleSource.POLICY_SETTINGS, locations)
    policy = http_hook_policy_from_settings(load_settings(locations), policy_settings)
    return await exec_http_hook(hook, hook_event, json_input, signal, policy=policy, transport=transport)


def build_hook_dispatcher(
    locations: SettingsLocations,
    *,
    session_id: str,
    cwd: str,
    project_dir: str,
    model: str,
    transcript_path: str = "",
    prompt_model_caller: PromptModelCaller | None = None,
    agent_runner: AgentHookRunner | None = None,
    http_transport: Any = None,
) -> HookDispatcher:
    snapshot = capture_hooks_config_snapshot(locations)
    caller = prompt_model_caller if prompt_model_caller is not None else build_prompt_model_caller()
    runner = agent_runner if agent_runner is not None else build_agent_hook_runner()
    return HookDispatcher(
        snapshot=snapshot,
        session_id=session_id,
        cwd=cwd,
        project_dir=project_dir,
        transcript_path=transcript_path,
        registry=AsyncHookRegistry(),
        prompt_executor=partial(exec_prompt_hook, model_caller=caller, default_model=model),
        agent_executor=partial(
            exec_agent_hook, agent_runner=runner, transcript_path=transcript_path, default_model=model
        ),
        http_executor=partial(_exec_http_hook_with_current_policy, locations=locations, transport=http_transport),
        settings_locations=locations,
    )


__all__ = ["build_hook_dispatcher"]
