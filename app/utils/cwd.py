from __future__ import annotations

from typing import Any

from app.bootstrap.state import get_cwd_state, get_original_cwd


def get_cwd(context: Any) -> str:
    return get_cwd_state(getattr(context, "workspace", None))


def get_original_cwd_for(context: Any) -> str:
    return get_original_cwd(getattr(context, "workspace", None))
