from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import uuid as uuid_module
from collections import OrderedDict
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, NoReturn

from app.cli.ndjson_safe_stringify import ndjson_safe_stringify
from app.types.permissions import PermissionBehavior, PermissionResult
from app.utils.control_message_compat import normalize_control_message_keys
from app.utils.permissions.permission_prompt_tool_result_schema import (
    parse_permission_prompt_output,
    permission_prompt_tool_result_to_permission_decision,
)
from app.utils.stream import Stream

logger = logging.getLogger(__name__)

SANDBOX_NETWORK_ACCESS_TOOL_NAME = "SandboxNetworkAccess"
MAX_RESOLVED_TOOL_USE_IDS = 1000
STREAM_CLOSED_BEFORE_RESPONSE = "Tool permission stream closed before response received"

Parser = Callable[[Any], Any]


class StreamClosedError(RuntimeError):
    ...


class RequestAbortedError(RuntimeError):
    ...


class ControlRequestError(RuntimeError):
    ...


def exit_with_message(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    sys.exit(1)


def serialize_decision_reason(reason: Mapping[str, Any] | None) -> str | None:
    if not reason:
        return None
    kind = reason.get("type")
    if kind in ("classifier", "hook", "asyncAgent", "sandboxOverride", "workingDir", "safetyCheck", "other"):
        text = reason.get("reason")
        return str(text) if text is not None else None
    return None


def build_requires_action_details(
    tool: Any, input_args: dict[str, Any], tool_use_id: str, request_id: str
) -> dict[str, Any]:
    try:
        description = None
        activity = getattr(tool, "get_activity_description", None)
        if activity is not None:
            description = activity(input_args)
        if description is None:
            summary = getattr(tool, "get_tool_use_summary", None)
            description = summary(input_args) if summary is not None else None
        if description is None:
            description = tool.user_facing_name(input_args)
    except Exception:
        description = tool.name
    return {"tool_name": tool.name, "action_description": description, "tool_use_id": tool_use_id,
            "request_id": request_id, "input": input_args}


@dataclass
class _Pending:
    request: dict[str, Any]
    future: asyncio.Future[Any]
    parse: Parser | None


async def stdin_blocks() -> AsyncIterator[str]:
    stdin = sys.stdin
    try:
        regular = _is_regular(stdin.fileno())
    except (AttributeError, OSError, ValueError):
        regular = True
    if regular:
        data = stdin.read()
        if data:
            yield data
        return
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    transport, _ = await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), stdin)
    try:
        while chunk := await reader.read(65536):
            yield chunk.decode("utf-8", errors="replace")
    finally:
        transport.close()


def _is_regular(fd: int) -> bool:
    import stat

    return stat.S_ISREG(os.fstat(fd).st_mode)


class StructuredIO:
    def __init__(
        self, input_blocks: AsyncIterable[str], replay_user_messages: bool = False,
        *, write_stdout: Callable[[str], None] | None = None,
        exit_with: Callable[[str], NoReturn] = exit_with_message,
    ) -> None:
        self._input = input_blocks
        self.replay_user_messages = replay_user_messages
        self._pending: dict[str, _Pending] = {}
        self.input_closed = False
        self._unexpected_response_callback: Callable[[dict[str, Any]], Awaitable[None]] | None = None
        self._resolved_tool_use_ids: OrderedDict[str, None] = OrderedDict()
        self._prepended_lines: list[str] = []
        self.outbound: Stream[dict[str, Any]] = Stream()
        self._write_stdout = write_stdout or _write_to_stdout
        self._exit = exit_with
        self.structured_input = self._read()
        self.on_permission_state: Callable[[dict[str, Any] | None], None] | None = None

    def _track_resolved_tool_use_id(self, request: Mapping[str, Any]) -> None:
        inner = request.get("request") or {}
        if inner.get("subtype") == "can_use_tool":
            self._resolved_tool_use_ids[str(inner.get("tool_use_id"))] = None
            if len(self._resolved_tool_use_ids) > MAX_RESOLVED_TOOL_USE_IDS:
                self._resolved_tool_use_ids.popitem(last=False)

    def prepend_user_message(self, content: str) -> None:
        self._prepended_lines.append(json.dumps({
            "type": "user", "session_id": "", "message": {"role": "user", "content": content},
            "parent_tool_use_id": None,
        }) + "\n")

    async def _read(self) -> AsyncIterator[dict[str, Any]]:
        content = ""

        async def split_and_process() -> AsyncIterator[dict[str, Any]]:
            nonlocal content
            while True:
                if self._prepended_lines:
                    content = "".join(self._prepended_lines) + content
                    self._prepended_lines = []
                newline = content.find("\n")
                if newline == -1:
                    return
                line, content = content[:newline], content[newline + 1:]
                message = await self.process_line(line)
                if message is not None:
                    yield message

        async for message in split_and_process():
            yield message
        async for block in self._input:
            content += block
            async for message in split_and_process():
                yield message
        if content:
            last = await self.process_line(content)
            if last is not None:
                yield last
        self.input_closed = True
        for pending in list(self._pending.values()):
            if not pending.future.done():
                pending.future.set_exception(StreamClosedError(STREAM_CLOSED_BEFORE_RESPONSE))

    def get_pending_permission_requests(self) -> list[dict[str, Any]]:
        return [p.request for p in self._pending.values()
                if (p.request.get("request") or {}).get("subtype") == "can_use_tool"]

    def set_unexpected_response_callback(self, callback: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self._unexpected_response_callback = callback

    def _settle(self, pending: _Pending, response: Mapping[str, Any]) -> None:
        if pending.future.done():
            return
        if response.get("subtype") == "error":
            pending.future.set_exception(ControlRequestError(str(response.get("error"))))
            return
        payload = response.get("response")
        if pending.parse is None:
            pending.future.set_result({})
            return
        try:
            pending.future.set_result(pending.parse(payload))
        except Exception as error:
            pending.future.set_exception(error)

    def inject_control_response(self, message: Mapping[str, Any]) -> None:
        response = message.get("response") or {}
        request_id = response.get("request_id")
        pending = self._pending.pop(str(request_id), None) if request_id else None
        if pending is None:
            return
        self._track_resolved_tool_use_id(pending.request)
        self.outbound.enqueue({"type": "control_cancel_request", "request_id": request_id})
        self._settle(pending, response)

    async def process_line(self, line: str) -> dict[str, Any] | None:
        if not line:
            return None
        try:
            message = normalize_control_message_keys(json.loads(line))
        except ValueError as error:
            self._exit(f"Error parsing streaming input line: {line}: {error}")
        if not isinstance(message, dict):
            self._exit(f"Error parsing streaming input line: {line}: not an object")
        kind = message.get("type")
        if kind == "keep_alive":
            return None
        if kind == "update_environment_variables":
            variables = message.get("variables") or {}
            for key, value in variables.items():
                os.environ[str(key)] = str(value)
            logger.debug("[structuredIO] applied update_environment_variables: %s", ", ".join(variables))
            return None
        if kind == "control_response":
            return await self._process_control_response(message)
        if kind not in ("user", "control_request", "assistant", "system"):
            logger.warning("Ignoring unknown message type: %s", kind)
            return None
        if kind == "control_request":
            if not message.get("request"):
                self._exit("Error: Missing request on control_request")
            return message
        if kind in ("assistant", "system"):
            return message
        role = (message.get("message") or {}).get("role")
        if role != "user":
            self._exit(f"Error: Expected message role 'user', got '{role}'")
        return message

    async def _process_control_response(self, message: dict[str, Any]) -> dict[str, Any] | None:
        response = message.get("response") or {}
        request_id = str(response.get("request_id"))
        pending = self._pending.get(request_id)
        if pending is None:
            payload = response.get("response") if response.get("subtype") == "success" else None
            tool_use_id = payload.get("toolUseID") if isinstance(payload, Mapping) else None
            if isinstance(tool_use_id, str) and tool_use_id in self._resolved_tool_use_ids:
                logger.debug("Ignoring duplicate control_response for already-resolved toolUseID=%s request_id=%s",
                             tool_use_id, request_id)
                return None
            if self._unexpected_response_callback is not None:
                await self._unexpected_response_callback(message)
            return None
        self._track_resolved_tool_use_id(pending.request)
        del self._pending[request_id]
        self._settle(pending, response)
        if response.get("subtype") == "error":
            return None
        return message if self.replay_user_messages else None

    async def write(self, message: Mapping[str, Any]) -> None:
        self._write_stdout(ndjson_safe_stringify(message) + "\n")

    def send_request(
        self, request: dict[str, Any], parse: Parser | None, signal: Any = None, request_id: str | None = None,
    ) -> Awaitable[Any]:
        request_id = request_id or str(uuid_module.uuid4())
        message = {"type": "control_request", "request_id": request_id, "request": request}
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        if self.input_closed:
            future.set_exception(StreamClosedError("Stream closed"))
            return future
        if signal is not None and signal.cancelled:
            future.set_exception(RequestAbortedError("Request aborted"))
            return future
        self._pending[request_id] = _Pending(request=message, future=future, parse=parse)
        self.outbound.enqueue(message)

        def aborted() -> None:
            self.outbound.enqueue({"type": "control_cancel_request", "request_id": request_id})
            self._track_resolved_tool_use_id(message)
            self._pending.pop(request_id, None)
            if not future.done():
                future.set_exception(RequestAbortedError("Request aborted"))

        remove = signal.add_listener(aborted) if signal is not None else None

        async def answer() -> Any:
            try:
                return await future
            finally:
                if remove is not None:
                    remove()
                self._pending.pop(request_id, None)

        return answer()

    def create_can_use_tool(
        self, on_permission_prompt: Callable[[dict[str, Any]], None] | None = None
    ) -> Callable[..., Awaitable[PermissionResult]]:
        from app.tool import CancelToken

        async def can_use_tool(
            tool: Any, input_args: dict[str, Any], result: PermissionResult, context: Any, tool_use_id: str
        ) -> PermissionResult:
            if result.behavior in (PermissionBehavior.ALLOW, PermissionBehavior.DENY):
                return result
            hook_abort = CancelToken()
            remove_parent = context.cancel.add_listener(hook_abort.cancel)
            hook_task = asyncio.ensure_future(execute_permission_request_hooks_for_sdk(
                tool, tool_use_id, input_args, context))
            request_id = str(uuid_module.uuid4())
            if on_permission_prompt is not None:
                on_permission_prompt(build_requires_action_details(tool, input_args, tool_use_id, request_id))
            request: dict[str, Any] = {
                "subtype": "can_use_tool", "tool_name": tool.name, "input": input_args,
                "permission_suggestions": _suggestions(result), "blocked_path": _blocked_path(result),
                "decision_reason": serialize_decision_reason(result.decision_reason), "tool_use_id": tool_use_id,
                "agent_id": getattr(context, "agent_id", None),
            }
            sdk_task = asyncio.ensure_future(self.send_request(
                {k: v for k, v in request.items() if v is not None}, parse_permission_prompt_output,
                hook_abort, request_id))
            try:
                done, _ = await asyncio.wait({hook_task, sdk_task}, return_when=asyncio.FIRST_COMPLETED)
                if hook_task in done:
                    decision = hook_task.result()
                    if decision is not None:
                        hook_abort.cancel()
                        sdk_task.add_done_callback(_swallow)
                        return decision
                answer = await sdk_task
                return await _decision_from_host(answer, tool, input_args, context)
            except Exception as error:
                sdk_task.add_done_callback(_swallow)
                return permission_prompt_tool_result_to_permission_decision(
                    {"behavior": "deny", "message": f"Tool permission request failed: {error}",
                     "toolUseID": tool_use_id}, tool, input_args, context)
            finally:
                remove_parent()
                if not hook_task.done():
                    hook_task.cancel()
                if not self.get_pending_permission_requests() and self.on_permission_state is not None:
                    self.on_permission_state(None)

        return can_use_tool

    def create_hook_callback(self, callback_id: str, timeout: float | None = None) -> Any:
        async def callback(hook_input: Mapping[str, Any], tool_use_id: str | None, abort: Any = None) -> dict[str, Any]:
            request: dict[str, Any] = {"subtype": "hook_callback", "callback_id": callback_id,
                                       "input": dict(hook_input)}
            if tool_use_id:
                request["tool_use_id"] = tool_use_id
            try:
                output = await self.send_request(request, _hook_output, abort)
                return dict(output)
            except Exception as error:
                print(f"Error in hook callback {callback_id}: {error}", file=sys.stderr)
                return {}

        from app.schemas.hooks import CallbackHook

        return CallbackHook(callback=callback, timeout=timeout)

    async def handle_elicitation(
        self, server_name: str, message: str, requested_schema: Mapping[str, Any] | None = None,
        signal: Any = None, mode: str | None = None, url: str | None = None, elicitation_id: str | None = None,
    ) -> dict[str, Any]:
        request = {"subtype": "elicitation", "mcp_server_name": server_name, "message": message, "mode": mode,
                   "url": url, "elicitation_id": elicitation_id,
                   "requested_schema": dict(requested_schema) if requested_schema is not None else None}
        try:
            result = await self.send_request({k: v for k, v in request.items() if v is not None},
                                             _elicitation_response, signal)
            return dict(result)
        except Exception:
            return {"action": "cancel"}

    def create_sandbox_ask_callback(self) -> Callable[[Mapping[str, Any]], Awaitable[bool]]:
        async def ask(host_pattern: Mapping[str, Any]) -> bool:
            host = host_pattern.get("host")
            try:
                result = await self.send_request({
                    "subtype": "can_use_tool", "tool_name": SANDBOX_NETWORK_ACCESS_TOOL_NAME,
                    "input": {"host": host}, "tool_use_id": str(uuid_module.uuid4()),
                    "description": f"Allow network connection to {host}?",
                }, parse_permission_prompt_output)
            except Exception:
                return False
            return bool(result.get("behavior") == "allow")

        return ask

    async def send_mcp_message(self, server_name: str, message: Mapping[str, Any]) -> Any:
        response = await self.send_request(
            {"subtype": "mcp_message", "server_name": server_name, "message": dict(message)}, _mcp_response)
        return response["mcp_response"]


def _swallow(task: asyncio.Future[Any]) -> None:
    if not task.cancelled():
        task.exception()


def _suggestions(result: PermissionResult) -> list[Any] | None:
    if result.suggestions is None:
        return None
    from app.utils.permissions.permission_update import permission_update_to_json

    return [permission_update_to_json(update) for update in result.suggestions]


def _blocked_path(result: PermissionResult) -> str | None:
    reason = result.decision_reason or {}
    blocked = reason.get("blockedPath") or reason.get("blocked_path")
    return str(blocked) if blocked else None


def _hook_output(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError("hook callback output: Expected object")
    return dict(raw)


def _elicitation_response(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or raw.get("action") not in ("accept", "decline", "cancel"):
        raise ValueError("elicitation response: Expected an action of accept, decline or cancel")
    return dict(raw)


def _mcp_response(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or "mcp_response" not in raw:
        raise ValueError("mcp_message response: mcp_response missing")
    return dict(raw)


async def _decision_from_host(
    answer: Mapping[str, Any], tool: Any, input_args: dict[str, Any], context: Any
) -> PermissionResult:
    from app.utils.permissions.permissions import check_rule_based_permissions

    decision = permission_prompt_tool_result_to_permission_decision(answer, tool, input_args, context)
    final_input = decision.updated_input
    if decision.behavior == PermissionBehavior.ALLOW and final_input is not None and final_input != input_args:
        recheck = await check_rule_based_permissions(tool, final_input, context)
        if recheck is not None and recheck.behavior == PermissionBehavior.DENY:
            return recheck
    return decision


async def execute_permission_request_hooks_for_sdk(
    tool: Any, tool_use_id: str, input_args: dict[str, Any], context: Any
) -> PermissionResult | None:
    from app.utils.permissions.permissions import (
        extract_permission_context,
        run_permission_request_hooks_for_headless_agent,
    )

    mode = extract_permission_context(context).mode
    return await run_permission_request_hooks_for_headless_agent(tool, input_args, tool_use_id, context, mode)


def _write_to_stdout(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


__all__ = [
    "MAX_RESOLVED_TOOL_USE_IDS",
    "SANDBOX_NETWORK_ACCESS_TOOL_NAME",
    "STREAM_CLOSED_BEFORE_RESPONSE",
    "ControlRequestError",
    "RequestAbortedError",
    "StreamClosedError",
    "StructuredIO",
    "build_requires_action_details",
    "execute_permission_request_hooks_for_sdk",
    "exit_with_message",
    "serialize_decision_reason",
    "stdin_blocks",
]
