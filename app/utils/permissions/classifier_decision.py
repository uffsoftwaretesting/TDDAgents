from __future__ import annotations

YOLO_CLASSIFIER_TOOL_NAME = "classify_result"

SAFE_YOLO_ALLOWLISTED_TOOLS: frozenset[str] = frozenset(
    {
        "ReadFile",
        "Grep",
        "Glob",
        "LSP",
        "ToolSearch",
        "ListMcpResourcesTool",
        "ReadMcpResourceTool",
        "TodoWrite",
        "TaskCreate",
        "TaskGet",
        "TaskUpdate",
        "TaskList",
        "TaskStop",
        "TaskOutput",
        "AskUserQuestion",
        "EnterPlanMode",
        "ExitPlanMode",
        "TeamCreate",
        "TeamDelete",
        "SendMessage",
        "Sleep",
        YOLO_CLASSIFIER_TOOL_NAME,
    }
)


def is_auto_mode_allowlisted_tool(tool_name: str) -> bool:
    return tool_name in SAFE_YOLO_ALLOWLISTED_TOOLS


__all__ = [
    "SAFE_YOLO_ALLOWLISTED_TOOLS",
    "YOLO_CLASSIFIER_TOOL_NAME",
    "is_auto_mode_allowlisted_tool",
]
