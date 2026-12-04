from __future__ import annotations

import os
import random
import re
import socket
import sys

REDIRECT_PORT_RANGE = (39152, 49151) if sys.platform == "win32" else (49152, 65535)
REDIRECT_PORT_FALLBACK = 3118
CALLBACK_PORT_ENV = "TDDAGENTS_MCP_OAUTH_CALLBACK_PORT"
MAX_PORT_ATTEMPTS = 100

_LEADING_INT = re.compile(r"^\s*([+-]?\d+)")


def build_redirect_uri(port: int = REDIRECT_PORT_FALLBACK) -> str:
    return f"http://localhost:{port}/callback"


def get_mcp_oauth_callback_port() -> int | None:
    match = _LEADING_INT.match(os.environ.get(CALLBACK_PORT_ENV, ""))
    port = int(match.group(1)) if match else 0
    return port if port > 0 else None


def _port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("", port))
        except OSError:
            return False
    return True


async def find_available_port() -> int:
    configured = get_mcp_oauth_callback_port()
    if configured:
        return configured
    low, high = REDIRECT_PORT_RANGE
    span = high - low + 1
    for _ in range(min(span, MAX_PORT_ATTEMPTS)):
        port = low + random.randrange(span)
        if _port_is_free(port):
            return port
    if _port_is_free(REDIRECT_PORT_FALLBACK):
        return REDIRECT_PORT_FALLBACK
    raise OSError("No available ports for OAuth redirect")


__all__ = [
    "CALLBACK_PORT_ENV",
    "MAX_PORT_ATTEMPTS",
    "REDIRECT_PORT_FALLBACK",
    "REDIRECT_PORT_RANGE",
    "build_redirect_uri",
    "find_available_port",
    "get_mcp_oauth_callback_port",
]
