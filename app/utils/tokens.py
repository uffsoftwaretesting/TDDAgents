from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.cost_tracker import usage_from_langchain
from app.utils.messages import Message, tool_calls_in


def estimate_string_tokens(text: str | None) -> int:
    if not text:
        return 0
    return (len(text) + 3) // 4


def estimate_block_tokens(block: Any) -> int:
    if isinstance(block, str):
        return estimate_string_tokens(block)
    if isinstance(block, dict):
        block_type = block.get("type")
        if block_type == "text":
            return estimate_string_tokens(block.get("text", ""))
        if block_type in _MEDIA_TYPES:
            return MEDIA_BLOCK_TOKENS
        if block_type == "thinking":
            return estimate_string_tokens(block.get("thinking", ""))
        if block_type == "tool_use":
            name = block.get("name", "")
            inp = block.get("input", "")
            inp_str = json.dumps(inp) if isinstance(inp, (dict, list)) else str(inp)
            return estimate_string_tokens(name) + estimate_string_tokens(inp_str)
        if block_type == "tool_result":
            content = block.get("content", "")
            content_str = json.dumps(content) if isinstance(content, (dict, list)) else str(content)
            return estimate_string_tokens(content_str)
        return estimate_string_tokens(json.dumps(block))
    return estimate_string_tokens(str(block))


def estimate_message_tokens(message: Message) -> int:
    tokens = 4
    content = getattr(message, "content", None)
    if isinstance(content, str):
        tokens += estimate_string_tokens(content)
    elif isinstance(content, (list, tuple)):
        for part in content:
            tokens += estimate_block_tokens(part)

    calls = tool_calls_in(message)
    for call in calls:
        tokens += estimate_string_tokens(call.get("name", ""))
        args = call.get("args", {})
        args_str = json.dumps(args) if isinstance(args, (dict, list)) else str(args)
        tokens += estimate_string_tokens(args_str)

    additional = getattr(message, "additional_kwargs", None)
    if isinstance(additional, dict) and "thinking" in additional:
        tokens += estimate_string_tokens(str(additional["thinking"]))

    return tokens


def count_messages_tokens(messages: Sequence[Message]) -> int:
    return sum(estimate_message_tokens(m) for m in messages)


@dataclass(frozen=True, slots=True)
class TokenWarningState:
    tokens: int
    model_limit: int
    is_warning: bool
    is_blocking_limit: bool


def calculate_token_warning_state(
    tokens: int,
    model_limit: int,
    warning_threshold: float = 0.8,
    blocking_threshold: float = 0.95,
) -> TokenWarningState:
    if model_limit <= 0:
        return TokenWarningState(
            tokens=tokens,
            model_limit=model_limit,
            is_warning=False,
            is_blocking_limit=False,
        )
    ratio = tokens / model_limit
    return TokenWarningState(
        tokens=tokens,
        model_limit=model_limit,
        is_warning=ratio >= warning_threshold,
        is_blocking_limit=ratio >= blocking_threshold,
    )


class TokenCounter:
    def count_string(self, text: str | None) -> int:
        return estimate_string_tokens(text)

    def count_message(self, message: Message) -> int:
        return estimate_message_tokens(message)

    def count_messages(self, messages: Sequence[Message]) -> int:
        return count_messages_tokens(messages)

    def warning_state(
        self,
        tokens: int,
        model_limit: int,
        warning_threshold: float = 0.8,
        blocking_threshold: float = 0.95,
    ) -> TokenWarningState:
        return calculate_token_warning_state(
            tokens, model_limit, warning_threshold, blocking_threshold
        )


MODEL_CONTEXT_WINDOW_DEFAULT = 200_000
COMPACT_MAX_OUTPUT_TOKENS = 20_000
MAX_OUTPUT_TOKENS_FOR_SUMMARY = 20_000
MAX_OUTPUT_TOKENS_DEFAULT = 32_000
MAX_OUTPUT_TOKENS_UPPER_LIMIT = 64_000
ONE_MILLION_CONTEXT = 1_000_000
MEDIA_BLOCK_TOKENS = 2000

_ONE_M_SUFFIX = re.compile(r"\[1m\]", re.IGNORECASE)
_LEADING_INT = re.compile(r"^\s*([+-]?\d+)")
_MEDIA_TYPES = frozenset({"image", "image_url", "document", "file"})


def _js_round(value: float) -> int:
    return math.floor(value + 0.5)


def _parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    match = _LEADING_INT.match(value)
    return int(match.group(1)) if match else None


def _json_compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, default=str)


def rough_token_count_estimation(content: str, bytes_per_token: float = 4) -> int:
    return _js_round(len(content) / bytes_per_token)


def _rough_for_block(block: Any) -> int:
    if isinstance(block, str):
        return rough_token_count_estimation(block)
    if not isinstance(block, dict):
        return rough_token_count_estimation(str(block))
    kind = block.get("type")
    if kind == "text":
        return rough_token_count_estimation(str(block.get("text") or ""))
    if kind in _MEDIA_TYPES:
        return MEDIA_BLOCK_TOKENS
    if kind == "tool_result":
        return _rough_for_content(block.get("content"))
    if kind == "tool_use":
        return rough_token_count_estimation(str(block.get("name", "")) + _json_compact(block.get("input") or {}))
    if kind == "thinking":
        return rough_token_count_estimation(str(block.get("thinking") or ""))
    if kind == "redacted_thinking":
        return rough_token_count_estimation(str(block.get("data") or ""))
    return rough_token_count_estimation(_json_compact(block))


def _rough_for_content(content: Any) -> int:
    if not content:
        return 0
    if isinstance(content, str):
        return rough_token_count_estimation(content)
    return sum(_rough_for_block(block) for block in content)


def rough_token_count_estimation_for_message(message: Message) -> int:
    kind = getattr(message, "type", None)
    if kind not in ("human", "ai", "tool"):
        return 0
    total = _rough_for_content(getattr(message, "content", None))
    if kind == "ai":
        for call in tool_calls_in(message):
            total += rough_token_count_estimation(str(call.get("name", "")) + _json_compact(call.get("args") or {}))
    return total


def rough_token_count_estimation_for_messages(messages: Sequence[Message]) -> int:
    return sum(rough_token_count_estimation_for_message(m) for m in messages)


def _is_synthetic(message: Message) -> bool:
    kwargs = getattr(message, "additional_kwargs", None)
    return isinstance(kwargs, dict) and (kwargs.get("is_api_error_message") is True or bool(kwargs.get("api_error")))


def get_token_usage(message: Message) -> dict[str, Any] | None:
    if getattr(message, "type", None) != "ai" or _is_synthetic(message):
        return None
    usage = getattr(message, "usage_metadata", None)
    return dict(usage) if usage is not None else None


def get_token_count_from_usage(usage: dict[str, Any]) -> int:
    return int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)


def get_current_usage(messages: Sequence[Message]) -> dict[str, int] | None:
    for message in reversed(messages):
        usage = usage_from_langchain(get_token_usage(message))
        if usage is not None:
            return {
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cache_creation_input_tokens": usage.cache_creation_input_tokens,
                "cache_read_input_tokens": usage.cache_read_input_tokens,
            }
    return None


def _assistant_message_id(message: Message) -> str | None:
    if getattr(message, "type", None) != "ai" or _is_synthetic(message):
        return None
    message_id = getattr(message, "id", None)
    return str(message_id) if message_id else None


def token_count_with_estimation(messages: Sequence[Message]) -> int:
    i = len(messages) - 1
    while i >= 0:
        usage = get_token_usage(messages[i])
        if usage is not None:
            response_id = _assistant_message_id(messages[i])
            if response_id:
                j = i - 1
                while j >= 0:
                    prior_id = _assistant_message_id(messages[j])
                    if prior_id == response_id:
                        i = j
                    elif prior_id is not None:
                        break
                    j -= 1
            return get_token_count_from_usage(usage) + rough_token_count_estimation_for_messages(messages[i + 1:])
        i -= 1
    return rough_token_count_estimation_for_messages(messages)


def _env_truthy(name: str) -> bool:
    value = os.environ.get(name)
    return value is not None and value.strip().lower() in ("1", "true", "yes", "on")


def has_1m_context(model: str) -> bool:
    if _env_truthy("TDDAGENTS_DISABLE_1M_CONTEXT"):
        return False
    return _ONE_M_SUFFIX.search(model) is not None


def get_context_window_for_model(model: str) -> int:
    if has_1m_context(model):
        return ONE_MILLION_CONTEXT
    return MODEL_CONTEXT_WINDOW_DEFAULT


def get_model_max_output_tokens(model: str) -> tuple[int, int]:
    m = model.lower()
    if "opus-4-6" in m:
        return 64_000, 128_000
    if "sonnet-4-6" in m:
        return 32_000, 128_000
    if "opus-4-5" in m or "sonnet-4" in m or "haiku-4" in m:
        return 32_000, 64_000
    if "opus-4-1" in m or "opus-4" in m:
        return 32_000, 32_000
    if "claude-3-opus" in m:
        return 4_096, 4_096
    if "claude-3-sonnet" in m:
        return 8_192, 8_192
    if "claude-3-haiku" in m:
        return 4_096, 4_096
    if "3-5-sonnet" in m or "3-5-haiku" in m:
        return 8_192, 8_192
    if "3-7-sonnet" in m:
        return 32_000, 64_000
    return MAX_OUTPUT_TOKENS_DEFAULT, MAX_OUTPUT_TOKENS_UPPER_LIMIT


def validate_bounded_int_env_var(value: str | None, default: int, upper_limit: int) -> int:
    if not value:
        return default
    parsed = _parse_int(value)
    if parsed is None or parsed <= 0:
        return default
    return min(parsed, upper_limit)


def get_max_output_tokens_for_model(model: str) -> int:
    default, upper = get_model_max_output_tokens(model)
    return validate_bounded_int_env_var(os.environ.get("TDDAGENTS_MAX_OUTPUT_TOKENS"), default, upper)


def get_effective_context_window_size(model: str) -> int:
    reserved = min(get_max_output_tokens_for_model(model), MAX_OUTPUT_TOKENS_FOR_SUMMARY)
    window = get_context_window_for_model(model)
    override = _parse_int(os.environ.get("TDDAGENTS_AUTO_COMPACT_WINDOW"))
    if override is not None and override > 0:
        window = min(window, override)
    return window - reserved
