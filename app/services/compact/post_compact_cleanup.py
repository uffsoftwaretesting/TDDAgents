from __future__ import annotations

from typing import Any

from app.constants.system_prompt_sections import invalidate_context_caches
from app.context import get_session_context


def _is_main_thread_compact(context: Any, query_source: str | None) -> bool:
    if query_source is not None:
        return query_source.startswith("repl_main_thread") or query_source == "sdk"
    return getattr(context, "agent_id", None) is None


def run_post_compact_cleanup(context: Any, *, query_source: str | None = None) -> None:
    run_id = getattr(context, "run_id", "") or ""
    if not run_id:
        return
    if _is_main_thread_compact(context, query_source):
        invalidate_context_caches(run_id=run_id)
        return
    session = get_session_context(run_id, getattr(context, "workspace", None))
    invalidate_context_caches(section_cache=session.section_cache)


__all__ = ["run_post_compact_cleanup"]
