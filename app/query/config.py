from __future__ import annotations

import os
from dataclasses import dataclass

from app.config.config import Config
from app.services.api.with_retry import DEFAULT_MAX_RETRIES


@dataclass(frozen=True, slots=True)
class Gates:
    coordinator_mode: bool
    emit_tool_use_summaries: bool


@dataclass(frozen=True, slots=True)
class RunConfig:
    run_id: str
    gates: Gates

    model: str = Config.MODEL

    fallback_model: str | None = None

    max_retries: int = DEFAULT_MAX_RETRIES
    permission_mode: str | None = None
    settings_path: str | None = None
    dangerously_skip_permissions: bool = False


def build_run_config(
    run_id: str,
    *,
    permission_mode: str | None = None,
    settings_path: str | None = None,
    dangerously_skip_permissions: bool = False,
) -> RunConfig:
    return RunConfig(
        run_id=run_id,
        gates=Gates(
            coordinator_mode=os.environ.get("TDDAGENTS_COORDINATOR_MODE", "").strip().lower()
            in ("1", "true", "yes", "on"),
            emit_tool_use_summaries=os.environ.get("TDDAGENTS_EMIT_TOOL_USE_SUMMARIES", "").strip().lower()
            in ("1", "true", "yes", "on"),
        ),
        model=Config.MODEL,
        fallback_model=getattr(Config, "FALLBACK_MODEL", None),
        permission_mode=permission_mode,
        settings_path=settings_path,
        dangerously_skip_permissions=dangerously_skip_permissions,
    )
