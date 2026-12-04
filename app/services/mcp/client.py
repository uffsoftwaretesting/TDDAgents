from __future__ import annotations

import asyncio
import base64
import dataclasses
import json
import logging
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import anyio
from mcp.client._transport import TransportStreams
from mcp.client.session import ClientRequestContext, ClientSession, ListRootsFnT
from mcp.client.sse import sse_client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.shared.message import SessionMessage
from mcp.types import (
    ElicitCompleteNotification,
    ElicitRequestParams,
    ElicitResult,
    Implementation,
    ListRootsResult,
    Root,
    jsonrpc_message_adapter,
)
from pydantic import FileUrl

from app.constants.product import VERSION
from app.services.mcp.auth import (
    ClaudeAuthProvider,
    McpTransportAuth,
    create_auth_fetch,
)
from app.services.mcp.normalization import normalize_name_for_mcp
from app.services.mcp.sdk_auth import UnauthorizedError
from app.services.mcp.types import (
    ConnectedMCPServer,
    FailedMCPServer,
    McpServerConfig,
    MCPServerConnection,
    NeedsAuthMCPServer,
    ServerResource,
)
from app.utils.mcp_validation import (
    MCPResultType,
    MCPToolResult,
    get_binary_blob_saved_message,
    get_content_size_estimate,
    get_format_description,
    get_large_output_instructions,
    mcp_content_needs_truncation,
    persist_binary_content,
    truncate_mcp_content_if_needed,
)
from app.utils.tool_result_storage import config_home, tool_results_dir
from app.utils.user_agent import get_tddagents_user_agent

if TYPE_CHECKING:
    from mcp.client.session import ElicitationFnT, MessageHandlerFnT

    from app.services.mcp.elicitation_handler import ElicitationCallback, OnElicitationComplete

logger = logging.getLogger(__name__)


HEADERS_HELPER_TIMEOUT_SECONDS = 10.0

TransportFactory = Callable[[str, McpServerConfig], AbstractAsyncContextManager[TransportStreams]]


def get_mcp_user_agent() -> str:
    return get_tddagents_user_agent()


def get_mcp_headers_from_helper(server_name: str, config: McpServerConfig) -> dict[str, str] | None:
    if not config.headers_helper:
        return None
    env = {**os.environ, "TDDAGENTS_MCP_SERVER_NAME": server_name, "TDDAGENTS_MCP_SERVER_URL": config.url or ""}
    try:
        done = subprocess.run(
            config.headers_helper, shell=True, check=False, capture_output=True, text=True,
            timeout=HEADERS_HELPER_TIMEOUT_SECONDS, env=env,
        )
        if done.returncode != 0 or not done.stdout:
            raise ValueError(f"headersHelper for MCP server '{server_name}' did not return a valid value")
        headers = json.loads(done.stdout.strip())
        if not isinstance(headers, dict):
            raise TypeError(
                f"headersHelper for MCP server '{server_name}' must return a JSON object with string key-value pairs"
            )
        for key, value in headers.items():
            if not isinstance(value, str):
                raise TypeError(
                    f"headersHelper for MCP server '{server_name}' returned non-string value for key "
                    f'"{key}": {type(value).__name__}'
                )
        return dict(headers)
    except (OSError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        logger.warning("MCP server %s: error getting headers from headersHelper: %s", server_name, exc)
        return None


def headers_helper_trusted(
    server_name: str, config: McpServerConfig, trust_check: Callable[[], bool] | None
) -> bool:
    if trust_check is None or not config.headers_helper or config.scope not in ("project", "local"):
        return True
    if trust_check():
        return True
    logger.error("Security: headersHelper for MCP server '%s' executed before workspace trust is confirmed.",
                 server_name)
    return False


def get_mcp_server_headers(server_name: str, config: McpServerConfig) -> dict[str, str]:
    return {**(config.headers or {}), **(get_mcp_headers_from_helper(server_name, config) or {})}


@asynccontextmanager
async def _stdio(name: str, config: McpServerConfig) -> AsyncIterator[TransportStreams]:
    params = StdioServerParameters(
        command=str(config.command), args=list(config.args), env={**os.environ, **(config.env or {})}
    )
    with tempfile.TemporaryFile("w+", encoding="utf-8") as errlog:
        try:
            async with stdio_client(params, errlog=errlog) as streams:
                yield streams
        except Exception:
            errlog.seek(0)
            stderr = errlog.read()
            if stderr:
                logger.warning("MCP server %s stderr: %s", name, stderr)
            raise


def transport_auth(name: str, config: McpServerConfig, headers: Mapping[str, str]) -> McpTransportAuth:
    return McpTransportAuth(ClaudeAuthProvider(name, config), str(config.url), create_auth_fetch(headers))


@asynccontextmanager
async def _reraise_auth_failure(auth: McpTransportAuth) -> AsyncIterator[None]:
    try:
        yield
    except Exception as exc:
        if auth.failure is not None and auth.failure is not exc:
            raise auth.failure from exc
        raise


@asynccontextmanager
async def _http(name: str, config: McpServerConfig) -> AsyncIterator[TransportStreams]:
    headers = {"User-Agent": get_mcp_user_agent(), **get_mcp_server_headers(name, config)}
    auth = transport_auth(name, config, headers)
    async with (
        _reraise_auth_failure(auth),
        create_mcp_http_client(headers=headers, auth=auth) as http_client,
        streamable_http_client(str(config.url), http_client=http_client) as streams,
    ):
        yield streams


@asynccontextmanager
async def _sse(name: str, config: McpServerConfig) -> AsyncIterator[TransportStreams]:
    headers = {"User-Agent": get_mcp_user_agent(), **get_mcp_server_headers(name, config)}
    auth = transport_auth(name, config, headers)
    async with _reraise_auth_failure(auth), sse_client(str(config.url), headers=headers, auth=auth) as streams:
        yield streams


@asynccontextmanager
async def websocket_client(url: str, headers: Mapping[str, str]) -> AsyncIterator[TransportStreams]:
    from websockets.asyncio.client import connect
    from websockets.typing import Subprotocol

    read_writer, read_stream = anyio.create_memory_object_stream[SessionMessage | Exception](0)
    write_stream, write_reader = anyio.create_memory_object_stream[SessionMessage](0)
    async with connect(url, subprotocols=[Subprotocol("mcp")], additional_headers=dict(headers)) as ws:

        async def ws_reader() -> None:
            async with read_writer:
                async for raw in ws:
                    try:
                        message = jsonrpc_message_adapter.validate_json(raw, by_name=False)
                    except ValueError as exc:
                        await read_writer.send(exc)
                        continue
                    await read_writer.send(SessionMessage(message))

        async def ws_writer() -> None:
            async with write_reader:
                async for session_message in write_reader:
                    await ws.send(session_message.message.model_dump_json(by_alias=True, exclude_unset=True))

        async with anyio.create_task_group() as tg:
            tg.start_soon(ws_reader)
            tg.start_soon(ws_writer)
            try:
                yield read_stream, write_stream
            finally:
                tg.cancel_scope.cancel()


@asynccontextmanager
async def _ws(name: str, config: McpServerConfig) -> AsyncIterator[TransportStreams]:
    headers = {"User-Agent": get_mcp_user_agent(), **get_mcp_server_headers(name, config)}
    async with websocket_client(str(config.url), headers) as streams:
        yield streams


_TRANSPORTS: dict[str, Callable[[str, McpServerConfig], AbstractAsyncContextManager[Any]]] = {
    "stdio": _stdio,
    "sse": _sse,
    "http": _http,
    "ws": _ws,
}


def open_transport(name: str, config: McpServerConfig) -> AbstractAsyncContextManager[TransportStreams]:
    opener = _TRANSPORTS.get(config.transport)
    if opener is None:
        raise ValueError(f"Unsupported server type: {config.transport}")
    return opener(name, config)


DEFAULT_CONNECTION_TIMEOUT_MS = 30000
DEFAULT_MCP_TOOL_TIMEOUT_MS = 100_000_000
MAX_MCP_DESCRIPTION_LENGTH = 2048
DESCRIPTION_TRUNCATION_SUFFIX = "… [truncated]"
MCP_TIMEOUT_ENV = "TDDAGENTS_MCP_TIMEOUT"
MCP_TOOL_TIMEOUT_ENV = "TDDAGENTS_MCP_TOOL_TIMEOUT"
LARGE_OUTPUT_FILES_ENV = "TDDAGENTS_ENABLE_MCP_LARGE_OUTPUT_FILES"
IMAGE_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})
CANCEL_POLL_SECONDS = 0.05

_LEADING_INT = re.compile(r"^\s*([+-]?\d+)")


def parse_int_env(name: str, default: int) -> int:
    match = _LEADING_INT.match(os.environ.get(name, ""))
    value = int(match.group(1)) if match else 0
    return value or default


def get_connection_timeout_ms() -> int:
    return parse_int_env(MCP_TIMEOUT_ENV, DEFAULT_CONNECTION_TIMEOUT_MS)


def get_mcp_tool_timeout_ms() -> int:
    return parse_int_env(MCP_TOOL_TIMEOUT_ENV, DEFAULT_MCP_TOOL_TIMEOUT_MS)


def truncate_description(text: str) -> str:
    if len(text) > MAX_MCP_DESCRIPTION_LENGTH:
        return text[:MAX_MCP_DESCRIPTION_LENGTH] + DESCRIPTION_TRUNCATION_SUFFIX
    return text


class McpToolCallError(Exception):
    def __init__(self, message: str, meta: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.meta = meta


MCP_AUTH_CACHE_TTL_MS = 15 * 60 * 1000
MCP_AUTH_CACHE_FILE = "mcp-needs-auth-cache.json"
_auth_cache_lock = threading.Lock()


def get_mcp_auth_cache_path() -> Path:
    return config_home() / MCP_AUTH_CACHE_FILE


def _read_mcp_auth_cache() -> dict[str, Any]:
    try:
        data = json.loads(get_mcp_auth_cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def is_mcp_auth_cached(server_id: str) -> bool:
    entry = _read_mcp_auth_cache().get(server_id)
    if not isinstance(entry, dict) or not isinstance(entry.get("timestamp"), (int, float)):
        return False
    return bool(time.time() * 1000 - entry["timestamp"] < MCP_AUTH_CACHE_TTL_MS)


def set_mcp_auth_cache_entry(server_id: str) -> None:
    with _auth_cache_lock:
        try:
            cache = _read_mcp_auth_cache()
            cache[server_id] = {"timestamp": int(time.time() * 1000)}
            path = get_mcp_auth_cache_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(cache), encoding="utf-8")
        except OSError:
            pass


def clear_mcp_auth_cache() -> None:
    try:
        get_mcp_auth_cache_path().unlink()
    except OSError:
        pass


async def handle_remote_auth_failure(name: str, config: McpServerConfig, transport_type: str) -> NeedsAuthMCPServer:
    label = {"sse": "SSE", "http": "HTTP", "claudeai-proxy": "claude.ai proxy"}[transport_type]
    logger.debug("MCP server %s: Authentication required for %s server", name, label)
    set_mcp_auth_cache_entry(name)
    return NeedsAuthMCPServer(name=name, config=config)


def _is_unauthorized(error: BaseException | None) -> bool:
    if isinstance(error, UnauthorizedError):
        return True
    if isinstance(error, BaseExceptionGroup):
        return any(_is_unauthorized(e) for e in error.exceptions)
    return False


async def _cancel_elicitation(context: ClientRequestContext, params: ElicitRequestParams) -> ElicitResult:
    return ElicitResult(action="cancel")


def _elicitation_callback(name: str, callback: ElicitationCallback | None) -> ElicitationFnT:
    if callback is None:
        return _cancel_elicitation

    async def elicit(context: ClientRequestContext, params: ElicitRequestParams) -> ElicitResult:
        return await callback(name, params)

    return elicit


def _message_handler(
    name: str, on_elicitation_complete: OnElicitationComplete | None
) -> MessageHandlerFnT | None:
    if on_elicitation_complete is None:
        return None

    async def handle(message: Any) -> None:
        if isinstance(message, ElicitCompleteNotification):
            await on_elicitation_complete(name, message.params.elicitation_id)

    return handle


def _roots_callback(cwd: str | Path) -> ListRootsFnT:
    async def list_roots(context: ClientRequestContext) -> ListRootsResult:
        return ListRootsResult(roots=[Root(uri=FileUrl(f"file://{Path(cwd).resolve()}"))])

    return list_roots


async def connect_to_server(
    name: str,
    config: McpServerConfig,
    *,
    cwd: str | Path,
    transport_factory: TransportFactory = open_transport,
    elicitation_callback: ElicitationCallback | None = None,
    on_elicitation_complete: OnElicitationComplete | None = None,
    trust_check: Callable[[], bool] | None = None,
) -> MCPServerConnection:
    if not headers_helper_trusted(name, config, trust_check):
        opener = transport_factory

        def transport_factory(server: str, cfg: McpServerConfig) -> Any:
            return opener(server, dataclasses.replace(cfg, headers_helper=None))

    ready = asyncio.Event()
    stop = asyncio.Event()
    box: dict[str, Any] = {}

    async def hold() -> None:
        try:
            async with (
                transport_factory(name, config) as streams,
                ClientSession(
                    streams[0],
                    streams[1],
                    elicitation_callback=_elicitation_callback(name, elicitation_callback),
                    list_roots_callback=_roots_callback(cwd),
                    message_handler=_message_handler(name, on_elicitation_complete),
                    client_info=Implementation(name="tddagents", title="TDDAgents", version=VERSION),
                ) as session,
            ):
                box["init"] = await session.initialize()
                box["session"] = session
                ready.set()
                await stop.wait()
        except Exception as exc:
            box["error"] = exc
        finally:
            ready.set()

    task = asyncio.create_task(hold(), name=f"mcp:{name}")
    timeout_ms = get_connection_timeout_ms()
    try:
        await asyncio.wait_for(ready.wait(), timeout_ms / 1000)
    except TimeoutError:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        message = f'MCP server "{name}" connection timed out after {timeout_ms}ms'
        logger.warning(message)
        return FailedMCPServer(name=name, config=config, error=message)

    if "session" not in box:
        await asyncio.gather(task, return_exceptions=True)
        error = box.get("error")
        if config.type in ("sse", "http") and _is_unauthorized(error):
            return await handle_remote_auth_failure(name, config, str(config.type))
        logger.warning("MCP server %s failed to connect: %s", name, error)
        return FailedMCPServer(name=name, config=config, error=str(error) if error is not None else None)

    async def cleanup() -> None:
        stop.set()
        await asyncio.gather(task, return_exceptions=True)

    init = box["init"]
    raw_instructions = init.instructions
    return ConnectedMCPServer(
        name=name,
        config=config,
        session=box["session"],
        capabilities=init.capabilities,
        instructions=truncate_description(raw_instructions) if raw_instructions else raw_instructions,
        server_info=init.server_info,
        cleanup=cleanup,
    )


async def fetch_tools_for_client(client: MCPServerConnection) -> list[Any]:
    if not isinstance(client, ConnectedMCPServer) or not getattr(client.capabilities, "tools", None):
        return []
    try:
        result = await client.session.list_tools()
    except Exception as exc:
        logger.warning("MCP server %s: failed to fetch tools: %s", client.name, exc)
        return []
    return list(result.tools)


async def fetch_resources_for_client(client: MCPServerConnection) -> list[ServerResource]:
    if not isinstance(client, ConnectedMCPServer) or not getattr(client.capabilities, "resources", None):
        return []
    try:
        result = await client.session.list_resources()
    except Exception as exc:
        logger.warning("MCP server %s: failed to fetch resources: %s", client.name, exc)
        return []
    return [
        ServerResource(
            uri=str(r.uri), name=r.name, server=client.name, mime_type=r.mime_type, description=r.description
        )
        for r in result.resources or ()
    ]


def _persist_id(server_name: str, kind: str) -> str:
    return f"mcp-{normalize_name_for_mcp(server_name)}-{kind}-{int(time.time() * 1000)}-{secrets.token_hex(3)}"


def _persist_blob_to_text_block(
    data: bytes, mime_type: str | None, server_name: str, source_description: str, *, run_id: str, cwd: str | Path
) -> list[dict[str, Any]]:
    try:
        path, size = persist_binary_content(data, mime_type, _persist_id(server_name, "blob"), run_id=run_id, cwd=cwd)
    except OSError as exc:
        return [{
            "type": "text",
            "text": f"{source_description}Binary content ({mime_type or 'unknown type'}, {len(data)} bytes) "
                    f"could not be saved to disk: {exc}",
        }]
    return [{"type": "text", "text": get_binary_blob_saved_message(str(path), mime_type, size, source_description)}]


def _image_block(data: str, mime_type: str | None) -> dict[str, Any]:
    ext = (mime_type or "").split("/")[1] if mime_type and "/" in mime_type else "png"
    return {"type": "image", "source": {"type": "base64", "media_type": f"image/{ext}", "data": data}}


def transform_result_content(
    item: Mapping[str, Any], server_name: str, *, run_id: str, cwd: str | Path
) -> list[dict[str, Any]]:
    kind = item.get("type")
    if kind == "text":
        return [{"type": "text", "text": item.get("text", "")}]
    if kind == "audio":
        return _persist_blob_to_text_block(
            base64.b64decode(str(item.get("data", ""))), item.get("mimeType"), server_name,
            f"[Audio from {server_name}] ", run_id=run_id, cwd=cwd,
        )
    if kind == "image":
        return [_image_block(str(item.get("data", "")), item.get("mimeType"))]
    if kind == "resource":
        resource = item.get("resource") or {}
        prefix = f"[Resource from {server_name} at {resource.get('uri')}] "
        if "text" in resource:
            return [{"type": "text", "text": f"{prefix}{resource['text']}"}]
        if "blob" in resource:
            mime_type = resource.get("mimeType")
            if (mime_type or "") in IMAGE_MIME_TYPES:
                return [{"type": "text", "text": prefix}, _image_block(str(resource["blob"]), mime_type)]
            return _persist_blob_to_text_block(
                base64.b64decode(str(resource["blob"])), mime_type, server_name, prefix, run_id=run_id, cwd=cwd
            )
        return []
    if kind == "resource_link":
        text = f"[Resource link: {item.get('name')}] {item.get('uri')}"
        if item.get("description"):
            text += f" ({item['description']})"
        return [{"type": "text", "text": text}]
    return []


def _js_typeof(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    return "object"


def infer_compact_schema(value: Any, depth: int = 2) -> str:
    if value is None:
        return "null"
    if isinstance(value, list):
        if not value:
            return "[]"
        return f"[{infer_compact_schema(value[0], depth - 1)}]"
    if isinstance(value, dict):
        if depth <= 0:
            return "{...}"
        entries = list(value.items())[:10]
        props = ", ".join(f"{k}: {infer_compact_schema(v, depth - 1)}" for k, v in entries)
        suffix = ", ..." if len(value) > 10 else ""
        return f"{{{props}{suffix}}}"
    return _js_typeof(value)


def _json_stringify(value: Any, indent: int | None = None) -> str:
    separators = (",", ":") if indent is None else (",", ": ")
    return json.dumps(value, ensure_ascii=False, indent=indent, separators=separators)


def transform_mcp_result(
    result: Mapping[str, Any], tool: str, name: str, *, run_id: str, cwd: str | Path
) -> tuple[MCPToolResult, MCPResultType, str | None]:
    if "toolResult" in result:
        return str(result["toolResult"]), "toolResult", None
    if result.get("structuredContent") is not None:
        structured = result["structuredContent"]
        return _json_stringify(structured), "structuredContent", infer_compact_schema(structured)
    if isinstance(result.get("content"), list):
        blocks = [
            block for item in result["content"]
            for block in transform_result_content(item, name, run_id=run_id, cwd=cwd)
        ]
        return blocks, "contentArray", infer_compact_schema(blocks)
    raise ValueError(f'MCP server "{name}" tool "{tool}": unexpected response format')


def _env_defined_falsy(name: str) -> bool:
    value = os.environ.get(name)
    return value is not None and value.strip().lower() in ("0", "false", "no", "off")


def process_mcp_result(
    result: Mapping[str, Any], tool: str, name: str, *, run_id: str, cwd: str | Path
) -> MCPToolResult:
    content, result_type, schema = transform_mcp_result(result, tool, name, run_id=run_id, cwd=cwd)
    if not mcp_content_needs_truncation(content):
        return content
    if _env_defined_falsy(LARGE_OUTPUT_FILES_ENV):
        return truncate_mcp_content_if_needed(content)
    if not content:
        return content
    if not isinstance(content, str) and any(block.get("type") == "image" for block in content):
        return truncate_mcp_content_if_needed(content)
    content_str = content if isinstance(content, str) else _json_stringify(content, indent=2)
    persist_id = (
        f"mcp-{normalize_name_for_mcp(name)}-{normalize_name_for_mcp(tool)}-{int(time.time() * 1000)}"
    )
    try:
        directory = tool_results_dir(run_id, cwd)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{persist_id}.{'txt' if isinstance(content, str) else 'json'}"
        path.write_text(content_str, encoding="utf-8")
    except OSError as exc:
        return (
            f"Error: result ({len(content_str):,} characters) exceeds maximum allowed tokens. Failed to save output "
            f"to file: {exc}. If this MCP server provides pagination or filtering tools, use them to retrieve "
            "specific portions of the data."
        )
    logger.debug("MCP %s/%s output persisted (%d estimated tokens)", name, tool, get_content_size_estimate(content))
    return get_large_output_instructions(str(path), len(content_str), get_format_description(result_type, schema))


async def _race_cancel(awaitable: Awaitable[Any], cancel: Any) -> Any:
    call = asyncio.ensure_future(awaitable)
    try:
        while True:
            done, _ = await asyncio.wait({call}, timeout=CANCEL_POLL_SECONDS)
            if done:
                return call.result()
            if cancel is not None and getattr(cancel, "cancelled", False):
                call.cancel()
                raise asyncio.CancelledError("MCP tool call aborted")
    finally:
        if not call.done():
            call.cancel()


async def call_mcp_tool(
    client: ConnectedMCPServer,
    tool: str,
    args: Mapping[str, Any],
    *,
    run_id: str,
    cwd: str | Path,
    meta: Mapping[str, Any] | None = None,
    cancel: Any = None,
) -> dict[str, Any]:
    timeout_ms = get_mcp_tool_timeout_ms()
    try:
        raw = await asyncio.wait_for(
            _race_cancel(
                client.session.call_tool(tool, dict(args), read_timeout_seconds=timeout_ms / 1000,
                                         meta=dict(meta) if meta else None),
                cancel,
            ),
            timeout_ms / 1000,
        )
    except TimeoutError:
        raise TimeoutError(f'MCP server "{client.name}" tool "{tool}" timed out after {timeout_ms // 1000}s') from None
    result = raw.model_dump(by_alias=True, exclude_none=True)
    if result.get("isError"):
        details = "Unknown error"
        content = result.get("content")
        if isinstance(content, list) and content:
            first = content[0]
            if isinstance(first, dict) and "text" in first:
                details = str(first["text"])
        elif "error" in result:
            details = str(result["error"])
        logger.warning("MCP server %s: %s", client.name, details)
        raise McpToolCallError(details, result.get("_meta"))
    out: dict[str, Any] = {
        "content": process_mcp_result(result, tool, client.name, run_id=run_id, cwd=cwd),
    }
    if result.get("_meta") is not None:
        out["_meta"] = result["_meta"]
    if result.get("structuredContent") is not None:
        out["structuredContent"] = result["structuredContent"]
    return out


async def read_resource(
    client: ConnectedMCPServer, uri: str, *, run_id: str, cwd: str | Path
) -> dict[str, Any]:
    result = await client.session.read_resource(uri)
    contents: list[dict[str, Any]] = []
    for index, item in enumerate(result.model_dump(by_alias=True, exclude_none=True).get("contents", [])):
        entry: dict[str, Any] = {"uri": item.get("uri")}
        if item.get("mimeType") is not None:
            entry["mimeType"] = item["mimeType"]
        if "text" in item:
            entry["text"] = item["text"]
        elif isinstance(item.get("blob"), str):
            persist_id = f"mcp-resource-{int(time.time() * 1000)}-{index}-{secrets.token_hex(3)}"
            try:
                path, size = persist_binary_content(
                    base64.b64decode(item["blob"]), item.get("mimeType"), persist_id, run_id=run_id, cwd=cwd
                )
            except OSError as exc:
                entry["text"] = f"Binary content could not be saved to disk: {exc}"
            else:
                entry["blobSavedTo"] = str(path)
                entry["text"] = get_binary_blob_saved_message(
                    str(path), item.get("mimeType"), size, f"[Resource from {client.name} at {item.get('uri')}] "
                )
        contents.append(entry)
    return {"contents": contents}


def get_mcp_instructions(clients: Sequence[MCPServerConnection]) -> str | None:
    blocks = [
        f"## {c.name}\n{c.instructions}"
        for c in clients
        if isinstance(c, ConnectedMCPServer) and c.instructions
    ]
    if not blocks:
        return None
    return (
        "# MCP Server Instructions\n\n"
        "The following MCP servers have provided instructions for how to use their tools and resources:\n\n"
        + "\n\n".join(blocks)
    )


__all__ = [
    "CANCEL_POLL_SECONDS",
    "DEFAULT_CONNECTION_TIMEOUT_MS",
    "DEFAULT_MCP_TOOL_TIMEOUT_MS",
    "DESCRIPTION_TRUNCATION_SUFFIX",
    "HEADERS_HELPER_TIMEOUT_SECONDS",
    "IMAGE_MIME_TYPES",
    "LARGE_OUTPUT_FILES_ENV",
    "MAX_MCP_DESCRIPTION_LENGTH",
    "MCP_AUTH_CACHE_FILE",
    "MCP_AUTH_CACHE_TTL_MS",
    "MCP_TIMEOUT_ENV",
    "MCP_TOOL_TIMEOUT_ENV",
    "McpToolCallError",
    "TransportFactory",
    "call_mcp_tool",
    "clear_mcp_auth_cache",
    "connect_to_server",
    "fetch_resources_for_client",
    "fetch_tools_for_client",
    "get_connection_timeout_ms",
    "get_mcp_auth_cache_path",
    "get_mcp_headers_from_helper",
    "get_mcp_instructions",
    "get_mcp_server_headers",
    "get_mcp_tool_timeout_ms",
    "get_mcp_user_agent",
    "handle_remote_auth_failure",
    "infer_compact_schema",
    "is_mcp_auth_cached",
    "open_transport",
    "parse_int_env",
    "process_mcp_result",
    "read_resource",
    "set_mcp_auth_cache_entry",
    "transform_mcp_result",
    "transform_result_content",
    "transport_auth",
    "truncate_description",
    "websocket_client",
]
