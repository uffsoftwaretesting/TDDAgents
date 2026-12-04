from __future__ import annotations

from typing import Any

from app.utils.mcp_validation import get_content_size_estimate

MCP_OUTPUT_WARNING_THRESHOLD_TOKENS = 10_000


def render_tool_result_message(output: Any, verbose: bool) -> str | None:
    if isinstance(output, list):
        content = "\n".join("[Image]" if isinstance(b, dict) and b.get("type") == "image"
                            else str(b.get("text") or "") if isinstance(b, dict) and b.get("type") == "text" else ""
                            for b in output)
    elif not output:
        content = "(No content)"
    else:
        content = str(output)
    tokens = get_content_size_estimate(output) if output else 0
    if tokens > MCP_OUTPUT_WARNING_THRESHOLD_TOKENS:
        return f"⚠ Large MCP response (~{tokens:,} tokens), this can fill up context quickly\n{content}"
    return content
