from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

ConfigScope = Literal["local", "user", "project", "dynamic", "enterprise", "claudeai", "managed"]

SERVER_TYPES = frozenset({"stdio", "sse", "sse-ide", "ws-ide", "http", "ws", "sdk", "claudeai-proxy"})


@dataclass(frozen=True)
class McpOAuthConfig:
    client_id: str | None = None
    callback_port: int | None = None
    auth_server_metadata_url: str | None = None
    xaa: bool | None = None


@dataclass(frozen=True)
class McpServerConfig:
    type: str | None
    scope: str
    command: str | None = None
    args: tuple[str, ...] = ()
    env: Mapping[str, str] | None = None
    url: str | None = None
    headers: Mapping[str, str] | None = None
    headers_helper: str | None = None
    oauth: McpOAuthConfig | None = None
    plugin_source: str | None = None

    @property
    def transport(self) -> str:
        return self.type or "stdio"


@dataclass(frozen=True)
class ValidationError:
    path: str
    message: str
    scope: str
    severity: Literal["fatal", "warning"]
    file: str | None = None
    suggestion: str | None = None
    server_name: str | None = None


def _string_map(value: Any) -> bool:
    return isinstance(value, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def adheres_to_oauth_schema(raw: Any) -> bool:
    if not isinstance(raw, dict):
        return False
    url = raw.get("authServerMetadataUrl")
    return (
        ("clientId" not in raw or isinstance(raw["clientId"], str))
        and ("callbackPort" not in raw or (_is_int(raw["callbackPort"]) and raw["callbackPort"] > 0))
        and ("authServerMetadataUrl" not in raw or (
            isinstance(url, str) and url.startswith("https://") and len(url) > len("https://")))
        and ("xaa" not in raw or isinstance(raw["xaa"], bool))
    )


def adheres_to_server_schema(raw: Any) -> bool:
    if not isinstance(raw, dict):
        return False
    kind = raw.get("type")
    if kind is not None and kind not in SERVER_TYPES:
        return False
    if kind in (None, "stdio"):
        command = raw.get("command")
        args = raw.get("args", [])
        return (
            isinstance(command, str) and bool(command)
            and isinstance(args, list) and all(isinstance(a, str) for a in args)
            and ("env" not in raw or _string_map(raw["env"]))
        )
    if kind == "sdk":
        return isinstance(raw.get("name"), str)
    if not isinstance(raw.get("url"), str):
        return False
    if kind in ("sse", "http", "ws"):
        return ("headers" not in raw or _string_map(raw["headers"])) and (
            "headersHelper" not in raw or isinstance(raw["headersHelper"], str)) and (
            kind == "ws" or "oauth" not in raw or adheres_to_oauth_schema(raw["oauth"]))
    required = "id" if kind == "claudeai-proxy" else "ideName"
    return isinstance(raw.get(required), str)


def server_config_from_raw(raw: Mapping[str, Any], scope: str) -> McpServerConfig:
    env = raw.get("env")
    headers = raw.get("headers")
    oauth = raw.get("oauth") if raw.get("type") in ("sse", "http") else None
    return McpServerConfig(
        type=raw.get("type"),
        scope=scope,
        command=raw.get("command"),
        args=tuple(raw.get("args") or ()),
        env=dict(env) if isinstance(env, dict) else None,
        url=raw.get("url"),
        headers=dict(headers) if isinstance(headers, dict) else None,
        headers_helper=raw.get("headersHelper"),
        oauth=McpOAuthConfig(
            client_id=oauth.get("clientId"),
            callback_port=oauth.get("callbackPort"),
            auth_server_metadata_url=oauth.get("authServerMetadataUrl"),
            xaa=oauth.get("xaa"),
        ) if isinstance(oauth, dict) else None,
    )


@dataclass(frozen=True)
class ServerResource:
    uri: str
    name: str
    server: str
    mime_type: str | None = None
    description: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"uri": self.uri, "name": self.name}
        if self.mime_type is not None:
            out["mimeType"] = self.mime_type
        if self.description:
            out["description"] = self.description
        out["server"] = self.server
        return out


@dataclass
class ConnectedMCPServer:
    name: str
    config: McpServerConfig
    session: Any
    capabilities: Any
    instructions: str | None = None
    server_info: Any = None
    cleanup: Callable[[], Awaitable[None]] | None = None
    type: Literal["connected"] = "connected"


@dataclass
class FailedMCPServer:
    name: str
    config: McpServerConfig
    error: str | None = None
    type: Literal["failed"] = "failed"


@dataclass
class DisabledMCPServer:
    name: str
    config: McpServerConfig
    type: Literal["disabled"] = "disabled"


@dataclass
class NeedsAuthMCPServer:
    name: str
    config: McpServerConfig
    type: Literal["needs-auth"] = "needs-auth"


MCPServerConnection = ConnectedMCPServer | FailedMCPServer | NeedsAuthMCPServer | DisabledMCPServer

__all__ = [
    "SERVER_TYPES",
    "ConfigScope",
    "ConnectedMCPServer",
    "DisabledMCPServer",
    "FailedMCPServer",
    "MCPServerConnection",
    "McpOAuthConfig",
    "McpServerConfig",
    "NeedsAuthMCPServer",
    "ServerResource",
    "ValidationError",
    "adheres_to_oauth_schema",
    "adheres_to_server_schema",
    "server_config_from_raw",
]
