from __future__ import annotations

import json
from typing import Any


def ndjson_safe_stringify(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    return text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


__all__ = ["ndjson_safe_stringify"]
