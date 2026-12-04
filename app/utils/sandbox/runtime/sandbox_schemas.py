from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TypedDict


@dataclass(frozen=True)
class FsReadRestrictionConfig:
    deny_only: list[str]
    allow_within_deny: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class FsWriteRestrictionConfig:
    allow_only: list[str]
    deny_within_allow: list[str]


@dataclass(frozen=True)
class NetworkRestrictionConfig:
    allowed_hosts: list[str] | None = None
    denied_hosts: list[str] | None = None


class NetworkHostPattern(TypedDict):
    host: str
    port: int | None


SandboxAskCallback = Callable[[NetworkHostPattern], Awaitable[bool]]


__all__ = [
    "FsReadRestrictionConfig",
    "FsWriteRestrictionConfig",
    "NetworkHostPattern",
    "NetworkRestrictionConfig",
    "SandboxAskCallback",
]
