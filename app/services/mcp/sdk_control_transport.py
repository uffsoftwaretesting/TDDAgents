from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any

import anyio
import mcp.types as mcp_types
from mcp.shared.message import SessionMessage

logger = logging.getLogger(__name__)

SendMcpMessage = Callable[[str, dict[str, Any]], Awaitable[Any]]


class SdkControlClientTransport:
    def __init__(self, server_name: str, send_mcp_message: SendMcpMessage) -> None:
        self.server_name = server_name
        self.send_mcp_message = send_mcp_message
        self.is_closed = False
        self._inbound: Any = None

    async def deliver(self, message: Mapping[str, Any]) -> None:
        if self._inbound is not None and not self.is_closed:
            await self._inbound.send(SessionMessage(mcp_types.jsonrpc_message_adapter.validate_python(dict(message))))

    @asynccontextmanager
    async def streams(self) -> AsyncIterator[tuple[Any, Any]]:
        read_send, read_receive = anyio.create_memory_object_stream[SessionMessage | Exception](16)
        write_send, write_receive = anyio.create_memory_object_stream[SessionMessage](16)
        self._inbound = read_send

        async def pump() -> None:
            async with write_receive:
                async for outgoing in write_receive:
                    message = outgoing.message
                    payload = message.model_dump(by_alias=True, mode="json", exclude_unset=True)
                    try:
                        answer = await self.send_mcp_message(self.server_name, payload)
                    except Exception as error:
                        if isinstance(message, mcp_types.JSONRPCRequest):
                            await read_send.send(SessionMessage(mcp_types.jsonrpc_message_adapter.validate_python({
                                "jsonrpc": "2.0", "id": message.id,
                                "error": {"code": mcp_types.INTERNAL_ERROR, "message": str(error)}})))
                        else:
                            logger.error("MCP server %s: SDK message failed: %s", self.server_name, error)
                        continue
                    if isinstance(message, mcp_types.JSONRPCRequest) and isinstance(answer, Mapping):
                        await read_send.send(SessionMessage(mcp_types.jsonrpc_message_adapter.validate_python(
                            dict(answer))))

        async with anyio.create_task_group() as group:
            group.start_soon(pump)
            try:
                yield read_receive, write_send
            finally:
                self.is_closed = True
                self._inbound = None
                group.cancel_scope.cancel()
                await read_send.aclose()


async def setup_sdk_mcp_clients(
    configs: Mapping[str, Any], send_mcp_message: SendMcpMessage, *, cwd: str,
    connect: Callable[..., Awaitable[Any]] | None = None,
) -> tuple[list[Any], list[Any], dict[str, SdkControlClientTransport]]:
    import asyncio
    import dataclasses

    from app.services.mcp.client import connect_to_server, fetch_tools_for_client
    from app.services.mcp.types import ConnectedMCPServer, FailedMCPServer
    from app.tools.mcp_tool.mcp_tool import build_mcp_tool

    connect = connect or connect_to_server
    transports: dict[str, SdkControlClientTransport] = {}

    async def one(name: str, config: Any) -> tuple[Any, list[Any]]:
        transport = SdkControlClientTransport(name, send_mcp_message)
        transports[name] = transport
        scoped = dataclasses.replace(config, scope="dynamic")
        try:
            client = await connect(name, scoped, cwd=cwd, transport_factory=lambda _n, _c: transport.streams())
            if not isinstance(client, ConnectedMCPServer):
                return client, []
            tools = []
            if getattr(client.capabilities, "tools", None):
                tools = [build_mcp_tool(client, d) for d in await fetch_tools_for_client(client)]
            return client, tools
        except Exception as error:
            logger.error("MCP server %s: Failed to connect SDK MCP server: %s", name, error)
            return FailedMCPServer(name=name, config=dataclasses.replace(config, scope="user")), []

    results = await asyncio.gather(*(one(name, config) for name, config in configs.items()))
    return [client for client, _ in results], [tool for _, tools in results for tool in tools], transports


__all__ = ["SdkControlClientTransport", "SendMcpMessage", "setup_sdk_mcp_clients"]
