from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

UTF8_BOM = "﻿"


def _reject_constant(name: str) -> Any:
    raise ValueError(f"Unexpected token {name} in JSON")


def safe_parse_json(text: str | None, should_log_error: bool = True) -> Any:
    if not text:
        return None
    try:
        return json.loads(text.removeprefix(UTF8_BOM), parse_constant=_reject_constant)
    except ValueError as error:
        if should_log_error:
            logger.error("%s", error)
        return None
