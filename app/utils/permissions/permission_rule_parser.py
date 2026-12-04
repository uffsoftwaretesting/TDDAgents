from __future__ import annotations


def escape_rule_content(content: str) -> str:
    return content.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def permission_rule_value_to_string(tool_name: str, rule_content: str | None) -> str:
    if not rule_content:
        return tool_name
    return f"{tool_name}({escape_rule_content(rule_content)})"
