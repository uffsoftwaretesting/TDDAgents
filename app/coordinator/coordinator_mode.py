from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.query.config import RunConfig
from app.tool import Tool
from app.tools.agent_tool.agent_tool_utils import ASYNC_AGENT_ALLOWED_TOOLS
from app.utils.frontmatter_parser import render_prompt

COORDINATOR_MODE_ENV = "TDDAGENTS_COORDINATOR_MODE"

AGENT_TOOL_NAME = "Agent"
TASK_STOP_TOOL_NAME = "TaskStop"
SEND_MESSAGE_TOOL_NAME = "SendMessage"
SYNTHETIC_OUTPUT_TOOL_NAME = "StructuredOutput"

COORDINATOR_MODE_ALLOWED_TOOLS = frozenset({
    AGENT_TOOL_NAME, TASK_STOP_TOOL_NAME, SEND_MESSAGE_TOOL_NAME, SYNTHETIC_OUTPUT_TOOL_NAME,
})

INTERNAL_WORKER_TOOLS = frozenset({SEND_MESSAGE_TOOL_NAME, SYNTHETIC_OUTPUT_TOOL_NAME})

_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "system" / "coordinator.md"

_PROMPT_VARS = {
    "AGENT_TOOL_NAME": AGENT_TOOL_NAME,
    "RUN_TESTS_TOOL_NAME": "RunTests",
    "TESTER": "tester",
    "DEVELOPER": "developer",
    "REFACTORER": "refactorer",
    "VERIFIER": "verification",
    "EXPLORE": "Explore",
    "PLAN": "Plan",
}


def is_coordinator_mode(config: RunConfig) -> bool:
    return config.gates.coordinator_mode


def apply_coordinator_tool_filter(tools: Sequence[Tool]) -> list[Tool]:
    return [t for t in tools if t.name in COORDINATOR_MODE_ALLOWED_TOOLS]


def get_coordinator_user_context() -> dict[str, str]:
    worker_tools = ", ".join(sorted(ASYNC_AGENT_ALLOWED_TOOLS - INTERNAL_WORKER_TOOLS))
    return {"workerToolsContext": f"Workers spawned via the {AGENT_TOOL_NAME} tool have access to these tools: "
                                  f"{worker_tools}"}


def get_coordinator_system_prompt(vars: dict[str, Any] | None = None) -> str:
    from app.tools.agent_tool.load_agents_dir import is_verification_agent_enabled

    text = _PROMPT_PATH.read_text(encoding="utf-8")
    if not is_verification_agent_enabled():
        text = "\n".join(line for line in text.splitlines() if "{{VERIFIER}}" not in line)
    return render_prompt(text, {**_PROMPT_VARS, **(vars or {})}).strip()


__all__ = [
    "COORDINATOR_MODE_ALLOWED_TOOLS",
    "COORDINATOR_MODE_ENV",
    "INTERNAL_WORKER_TOOLS",
    "apply_coordinator_tool_filter",
    "get_coordinator_system_prompt",
    "get_coordinator_user_context",
    "is_coordinator_mode",
]
