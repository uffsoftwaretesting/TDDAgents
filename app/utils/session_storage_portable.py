from __future__ import annotations

from pathlib import Path

from app.utils.tool_result_storage import config_home, sanitize_path


def get_projects_dir() -> Path:
    return config_home() / "projects"


def get_project_dir(cwd: str | Path) -> Path:
    return get_projects_dir() / sanitize_path(str(cwd))


def get_transcript_path(session_id: str, cwd: str | Path) -> Path:
    return get_project_dir(cwd) / f"{session_id}.jsonl"


def get_agent_transcript_path(session_id: str, agent_id: str, cwd: str | Path, subdir: str | None = None) -> Path:
    base = get_project_dir(cwd) / session_id / "subagents"
    if subdir:
        base = base / subdir
    return base / f"agent-{agent_id}.jsonl"


__all__ = ["get_agent_transcript_path", "get_project_dir", "get_projects_dir", "get_transcript_path"]
