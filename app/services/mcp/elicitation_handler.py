from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from mcp.types import (
    ElicitRequestFormParams,
    ElicitRequestParams,
    ElicitRequestURLParams,
    ElicitResult,
)

from app.utils.hooks.hooks import (
    HookDispatcher,
    execute_elicitation_hooks,
    execute_elicitation_result_hooks,
    execute_notification_hooks,
)

logger = logging.getLogger(__name__)

ElicitationCallback = Callable[[str, ElicitRequestParams], Awaitable[ElicitResult]]
OnElicitationComplete = Callable[[str, str], Awaitable[None]]
AskHost = Callable[
    [str, str, Mapping[str, Any] | None, str, str | None, str | None], Awaitable[Mapping[str, Any]]
]
EmitElicitationComplete = Callable[[str, str], None]


def get_elicitation_mode(params: ElicitRequestParams) -> str:
    return "url" if params.mode == "url" else "form"


def _url_of(params: ElicitRequestParams) -> str | None:
    return params.url if isinstance(params, ElicitRequestURLParams) else None


def _elicitation_id_of(params: ElicitRequestParams) -> str | None:
    return params.elicitation_id if isinstance(params, ElicitRequestURLParams) else None


def _requested_schema_of(params: ElicitRequestParams) -> dict[str, Any] | None:
    return params.requested_schema if isinstance(params, ElicitRequestFormParams) else None


def _notify(dispatcher: HookDispatcher | None, message: str, notification_type: str) -> None:
    if dispatcher is not None:
        dispatcher.spawn_background(execute_notification_hooks(dispatcher, message, notification_type))


async def run_elicitation_hooks(
    dispatcher: HookDispatcher | None,
    server_name: str,
    params: ElicitRequestParams,
    signal: Any = None,
) -> ElicitResult | None:
    try:
        outcome = await execute_elicitation_hooks(
            dispatcher, server_name, params.message, requested_schema=_requested_schema_of(params),
            signal=signal, mode=get_elicitation_mode(params), url=_url_of(params),
            elicitation_id=_elicitation_id_of(params),
        )
        if outcome.blocking_error is not None:
            return ElicitResult(action="decline")
        response = outcome.elicitation_response
        if response is not None:
            return ElicitResult.model_validate({"action": response.action, "content": response.content})
        return None
    except Exception as exc:
        logger.error("MCP server %s: Elicitation hook error: %s", server_name, exc)
        return None


async def run_elicitation_result_hooks(
    dispatcher: HookDispatcher | None,
    server_name: str,
    result: ElicitResult,
    signal: Any = None,
    mode: str | None = None,
    elicitation_id: str | None = None,
) -> ElicitResult:
    try:
        outcome = await execute_elicitation_result_hooks(
            dispatcher, server_name, result.action, content=result.content, signal=signal, mode=mode,
            elicitation_id=elicitation_id,
        )
        if outcome.blocking_error is not None:
            _notify(dispatcher, f'Elicitation response for server "{server_name}": decline', "elicitation_response")
            return ElicitResult(action="decline")
        response = outcome.elicitation_result_response
        final = result
        if response is not None:
            content = response.content if response.content is not None else result.content
            final = ElicitResult.model_validate({"action": response.action, "content": content})
        _notify(dispatcher, f'Elicitation response for server "{server_name}": {final.action}',
                "elicitation_response")
        return final
    except Exception as exc:
        logger.error("MCP server %s: ElicitationResult hook error: %s", server_name, exc)
        _notify(dispatcher, f'Elicitation response for server "{server_name}": {result.action}',
                "elicitation_response")
        return result


def build_elicitation_callback(dispatcher: HookDispatcher | None, ask_host: AskHost) -> ElicitationCallback:
    async def handle(server_name: str, params: ElicitRequestParams) -> ElicitResult:
        logger.debug("MCP server %s: Elicitation request received in print mode: %s", server_name,
                     params.model_dump(by_alias=True, exclude_none=True))
        mode = get_elicitation_mode(params)
        hook_response = await run_elicitation_hooks(dispatcher, server_name, params)
        if hook_response is not None:
            logger.debug("MCP server %s: Elicitation resolved by hook: %s", server_name,
                         hook_response.model_dump(by_alias=True, exclude_none=True))
            return hook_response
        elicitation_id = _elicitation_id_of(params)
        raw = await ask_host(server_name, params.message, _requested_schema_of(params), mode, _url_of(params),
                             elicitation_id)
        return await run_elicitation_result_hooks(
            dispatcher, server_name, ElicitResult.model_validate(dict(raw)), None, mode, elicitation_id)

    return handle


def build_elicitation_complete_handler(
    dispatcher: HookDispatcher | None, emit: EmitElicitationComplete | None = None
) -> OnElicitationComplete:
    async def on_complete(server_name: str, elicitation_id: str) -> None:
        logger.debug("MCP server %s: Elicitation completion notification: %s", server_name, elicitation_id)
        _notify(dispatcher, f'MCP server "{server_name}" confirmed elicitation {elicitation_id} complete',
                "elicitation_complete")
        if emit is not None:
            emit(server_name, elicitation_id)

    return on_complete


__all__ = [
    "AskHost",
    "ElicitationCallback",
    "EmitElicitationComplete",
    "OnElicitationComplete",
    "build_elicitation_callback",
    "build_elicitation_complete_handler",
    "get_elicitation_mode",
    "run_elicitation_hooks",
    "run_elicitation_result_hooks",
]
