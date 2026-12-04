from __future__ import annotations

from typing import Any


def render_tool_use_message(input: dict[str, Any], verbose: bool) -> str | None:
    return ""


def _tests_part(output: dict[str, Any]) -> str:
    tests = output.get("tests")
    if tests is None:
        return "no JUnit report"
    counts = [f"{tests} {'test' if tests == 1 else 'tests'}"]
    for key, word in (("failures", "failed"), ("errors", "errored"), ("skipped", "skipped")):
        if output.get(key):
            counts.append(f"{output[key]} {word}")
    if len(counts) == 1 and tests > 0 and output.get("exitCode") == 0:
        counts[0] += " passed"
    return ", ".join(counts)


def render_tool_result_message(output: Any, verbose: bool) -> str | None:
    if not isinstance(output, dict) or "exitCode" not in output:
        return None
    parts = [f"exit {output['exitCode']}", _tests_part(output)]
    if output.get("coverage") is not None:
        parts.append(f"coverage {float(output['coverage']):.1f}%")
    if output.get("phase"):
        parts.append(str(output["phase"]))
    return " · ".join(parts)


__all__ = ["render_tool_result_message", "render_tool_use_message"]
