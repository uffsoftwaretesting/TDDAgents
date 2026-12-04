from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app.types.hooks import get_user_prompt_submit_hook_blocking_message
from app.utils.hooks.hooks import (
    HookDispatcher,
    execute_session_start_hooks,
    execute_user_prompt_submit_hooks,
)
from app.utils.messages import HookAttachment, Message, create_attachment_message

logger = logging.getLogger(__name__)


async def ensure_plugin_hooks_loaded(dispatcher: HookDispatcher | None, source: str) -> None:
    if dispatcher is None or getattr(dispatcher, "settings_locations", None) is None:
        return
    if dispatcher.snapshot.managed_only:
        logger.debug("Skipping plugin hooks - allowManagedHooksOnly is enabled")
        return
    from app.utils.plugins.load_plugin_hooks import load_plugin_hooks

    try:
        await load_plugin_hooks(dispatcher)
    except Exception as exc:
        logger.error("Failed to load plugin hooks during %s: %s", source, exc)


@dataclass
class SessionStartOutcome:
    messages: list[Message] = field(default_factory=list)
    initial_user_message: str | None = None


async def process_session_start_hooks(
    dispatcher: HookDispatcher | None,
    source: str,
    agent_type: str | None = None,
    model: str | None = None,
) -> SessionStartOutcome:
    outcome = SessionStartOutcome()
    await ensure_plugin_hooks_loaded(dispatcher, source)
    contexts: list[str] = []
    async for result in execute_session_start_hooks(dispatcher, source, agent_type, model):
        if result.attachment is not None:
            message = create_attachment_message(result.attachment)
            if message is not None:
                outcome.messages.append(message)
        if result.additional_contexts:
            contexts.extend(result.additional_contexts)
        if result.initial_user_message:
            outcome.initial_user_message = result.initial_user_message
    if contexts:
        message = create_attachment_message(
            HookAttachment(
                type="hook_additional_context",
                content=tuple(contexts),
                hook_name="SessionStart",
                tool_use_id="SessionStart",
                hook_event="SessionStart",
            )
        )
        if message is not None:
            outcome.messages.append(message)
    return outcome


@dataclass
class UserPromptSubmitOutcome:
    messages: list[Message] = field(default_factory=list)
    should_query: bool = True
    blocked_message: str | None = None
    stopped_message: str | None = None


async def process_user_prompt_submit_hooks(
    context: object, prompt: str, permission_mode: str
) -> UserPromptSubmitOutcome:
    outcome = UserPromptSubmitOutcome()
    async for result in execute_user_prompt_submit_hooks(context, prompt, permission_mode):
        if result.blocking_error is not None:
            blocking = get_user_prompt_submit_hook_blocking_message(result.blocking_error)
            return UserPromptSubmitOutcome(
                should_query=False, blocked_message=f"{blocking}\n\nOriginal prompt: {prompt}"
            )
        if result.prevent_continuation:
            outcome.stopped_message = "Operation stopped by hook" + (
                f": {result.stop_reason}" if result.stop_reason else ""
            )
            outcome.should_query = False
            return outcome
        if result.additional_contexts:
            message = create_attachment_message(
                HookAttachment(
                    type="hook_additional_context",
                    content=tuple(result.additional_contexts),
                    hook_name="UserPromptSubmit",
                    tool_use_id="hook-UserPromptSubmit",
                    hook_event="UserPromptSubmit",
                )
            )
            if message is not None:
                outcome.messages.append(message)
        if result.attachment is not None:
            message = create_attachment_message(result.attachment)
            if message is not None:
                outcome.messages.append(message)
    return outcome


__all__ = [
    "SessionStartOutcome",
    "UserPromptSubmitOutcome",
    "process_session_start_hooks",
    "process_user_prompt_submit_hooks",
]
