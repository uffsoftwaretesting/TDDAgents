from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

SecureStorageData = dict[str, Any]


@dataclass(frozen=True)
class SecureStorageUpdateResult:
    success: bool
    warning: str | None = None


class SecureStorage(Protocol):
    name: str

    def read(self) -> SecureStorageData | None:
        ...

    async def read_async(self) -> SecureStorageData | None:
        ...

    def update(self, data: SecureStorageData) -> SecureStorageUpdateResult:
        ...

    def delete(self) -> bool:
        ...


__all__ = ["SecureStorage", "SecureStorageData", "SecureStorageUpdateResult"]
