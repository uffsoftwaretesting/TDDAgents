from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any

import yaml

_INNER_HTML_COMMENT_RE = re.compile(r"<!--((?!<!--)[\s\S])*?-->")


def strip_html_comments(text: str) -> str:
    prev = None
    curr = text
    while prev != curr:
        prev = curr
        curr = _INNER_HTML_COMMENT_RE.sub("", curr)
    return curr


logger = logging.getLogger(__name__)

_VAR_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}|\$\{([A-Za-z0-9_]+)\}|\{([A-Za-z0-9_]+)\}")


def render_prompt(
    template: str,
    vars: Mapping[str, Any] | None = None,
    strip_comments: bool = True,
) -> str:
    text = template
    if strip_comments:
        text = strip_html_comments(text)

    if not vars:
        return text

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1) or match.group(2) or match.group(3)
        if key in vars:
            return str(vars[key])
        return match.group(0)

    return _VAR_RE.sub(_replace, text)


def parse_markdown_frontmatter(content: str) -> tuple[dict[str, Any], str]:
    stripped = content.lstrip()
    if stripped.startswith("---"):
        parts = stripped.split("---", 2)
        if len(parts) >= 3:
            raw_fm = parts[1]
            body = parts[2]
            try:
                data = yaml.safe_load(raw_fm)
                fm = data if isinstance(data, dict) else {}
            except Exception as e:
                logger.warning("Failed to parse YAML frontmatter: %s", e)
                fm = {}
            return fm, body.strip()

    return {}, content.strip()


__all__ = [
    "parse_markdown_frontmatter",
    "render_prompt",
]
