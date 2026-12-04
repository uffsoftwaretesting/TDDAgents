from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any, TypeVar

from app.utils.sandbox.runtime.http_proxy import HttpProxyServerOptions, start_http_proxy_server
from app.utils.sandbox.runtime.linux_network_bridge import (
    LinuxNetworkBridgeContext,
    initialize_linux_network_bridge,
    shutdown_linux_network_bridge,
)
from app.utils.sandbox.runtime.socks_proxy import start_socks_proxy_server

logger = logging.getLogger("TDDOrchestrator.Sandbox")

T = TypeVar("T")

LOOP_CALL_TIMEOUT_SECONDS = 30

Filter = Callable[[int, str], Awaitable[bool]]
GetMitmSocketPath = Callable[[str], "str | None"]


class ProxyLoop:
    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="tddagents-sandbox-proxy", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def call(self, coro: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout=LOOP_CALL_TIMEOUT_SECONDS)

    def stop(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=LOOP_CALL_TIMEOUT_SECONDS)
        if not self._thread.is_alive():
            self.loop.close()


def call_on_loop(ask: Callable[[Any], Awaitable[bool]], loop: asyncio.AbstractEventLoop | None
                 ) -> Callable[[Any], Awaitable[bool]]:
    if loop is None:
        return ask

    async def on_caller_loop(pattern: Any) -> bool:
        async def run() -> bool:
            return await ask(pattern)

        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(run(), loop))

    return on_caller_loop


@dataclass
class HostNetworkContext:
    http_proxy_port: int
    socks_proxy_port: int
    linux_bridge: LinuxNetworkBridgeContext | None = None
    proxy_loop: ProxyLoop | None = None
    servers: list[asyncio.Server] = field(default_factory=list)

    def close(self) -> None:
        if self.linux_bridge is not None:
            shutdown_linux_network_bridge(self.linux_bridge)
            self.linux_bridge = None
        if self.proxy_loop is not None:
            servers = list(self.servers)

            async def close_all() -> None:
                for server in servers:
                    server.close()
                for server in servers:
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(server.wait_closed(), timeout=1)

            with contextlib.suppress(Exception):
                self.proxy_loop.call(close_all())
            self.proxy_loop.stop()
            self.proxy_loop = None
        self.servers = []


def start_host_network(
    filter_request: Filter, *, get_mitm_socket_path: GetMitmSocketPath | None = None,
    http_proxy_port: int | None = None, socks_proxy_port: int | None = None, linux: bool = True,
) -> HostNetworkContext:
    context = HostNetworkContext(http_proxy_port=0, socks_proxy_port=0)
    try:
        if http_proxy_port is None or socks_proxy_port is None:
            context.proxy_loop = ProxyLoop()
        if http_proxy_port is not None:
            logger.debug("Using external HTTP proxy on port %s", http_proxy_port)
            context.http_proxy_port = http_proxy_port
        else:
            assert context.proxy_loop is not None
            server, port = context.proxy_loop.call(start_http_proxy_server(
                HttpProxyServerOptions(filter=filter_request, get_mitm_socket_path=get_mitm_socket_path)))
            context.servers.append(server)
            context.http_proxy_port = port
        if socks_proxy_port is not None:
            logger.debug("Using external SOCKS proxy on port %s", socks_proxy_port)
            context.socks_proxy_port = socks_proxy_port
        else:
            assert context.proxy_loop is not None
            server, port = context.proxy_loop.call(start_socks_proxy_server(filter_request))
            context.servers.append(server)
            context.socks_proxy_port = port
        if linux:
            context.linux_bridge = initialize_linux_network_bridge(context.http_proxy_port, context.socks_proxy_port)
        logger.debug("Network infrastructure initialized")
        return context
    except BaseException:
        context.close()
        raise


__all__ = [
    "LOOP_CALL_TIMEOUT_SECONDS",
    "HostNetworkContext",
    "ProxyLoop",
    "call_on_loop",
    "start_host_network",
]
