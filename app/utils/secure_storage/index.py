from __future__ import annotations

from app.utils.secure_storage.plain_text_storage import plain_text_storage
from app.utils.secure_storage.types import SecureStorage


def get_secure_storage() -> SecureStorage:
    return plain_text_storage


def clear_keychain_cache() -> None:
    ...


__all__ = ["clear_keychain_cache", "get_secure_storage"]
