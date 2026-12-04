from __future__ import annotations

import json
from typing import Any

from app.utils.settings.types import settings_json_schema


def _output_mode(node: Any) -> Any:
    if isinstance(node, list):
        return [_output_mode(item) for item in node]
    if not isinstance(node, dict):
        return node
    converted = {key: _output_mode(value) for key, value in node.items()}
    if node.get("type") == "object" and "properties" in node and "additionalProperties" not in node:
        converted["additionalProperties"] = False
    return converted


def generate_settings_json_schema() -> str:
    return json.dumps(_output_mode(settings_json_schema()), indent=2, ensure_ascii=False)


def generate_settings_schema() -> str:
    return json.dumps(settings_json_schema(), indent=2, ensure_ascii=False)


__all__ = ["generate_settings_json_schema", "generate_settings_schema"]
