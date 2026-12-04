from __future__ import annotations

import logging
import random
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_MAX_RETRIES = 10

BASE_DELAY_MS = 500

DEFAULT_MAX_DELAY_MS = 32_000

JITTER_FACTOR = 0.25

MAX_529_RETRIES = 3

FLOOR_OUTPUT_TOKENS = 3000

CONTEXT_OVERFLOW_SAFETY_BUFFER = 1000

OVERLOADED_ERROR_MARKER = '"type":"overloaded_error"'

_REVOKED_OAUTH = "OAuth token has been revoked"

_CONTEXT_OVERFLOW = re.compile(
    r"input length and `max_tokens` exceed context limit:\s*(\d+)\s*\+\s*(\d+)\s*>\s*(\d+)"
)

_LEADING_INT = re.compile(r"\s*([+-]?[0-9]+)")


class CannotRetryError(Exception):
    def __init__(self, original_error: BaseException | None, context: RetryContext | None = None) -> None:
        super().__init__(str(original_error) if original_error is not None else "retries exhausted")
        self.original_error = original_error
        self.context = context


class FallbackTriggeredError(Exception):
    def __init__(self, original_model: str, fallback_model: str) -> None:
        super().__init__(f"Model fallback triggered: {original_model} -> {fallback_model}")
        self.original_model = original_model
        self.fallback_model = fallback_model


@dataclass(frozen=True, slots=True)
class RetryContext:
    model: str
    max_tokens_override: int | None = None


@dataclass(frozen=True, slots=True)
class RetryNotice:
    error: BaseException
    delay_ms: float
    attempt: int
    max_retries: int


@dataclass(frozen=True, slots=True)
class RetryOptions:
    model: str
    max_retries: int = DEFAULT_MAX_RETRIES
    fallback_model: str | None = None
    initial_consecutive_529_errors: int = 0
    on_notice: Callable[[RetryNotice], None] | None = None
    thinking_budget_tokens: int = 0
    is_cancelled: Callable[[], bool] | None = None
    sleep: Callable[[float], Awaitable[None]] | None = None
    random: Callable[[], float] = field(default=random.random)


def js_parse_int(value: str | None) -> int | None:
    match = _LEADING_INT.match(value or "")
    return int(match.group(1)) if match is not None else None


def _header(error: BaseException, name: str) -> str | None:
    for holder in (error, getattr(error, "response", None)):
        headers = getattr(holder, "headers", None)
        if headers is None:
            continue
        if isinstance(headers, Mapping):
            for key, value in headers.items():
                if str(key).lower() == name:
                    return str(value)
        getter = getattr(headers, "get", None)
        if callable(getter):
            try:
                found = getter(name)
            except Exception:
                found = None
            if found is not None:
                return str(found)
    return None


def get_retry_after(error: BaseException) -> str | None:
    return _header(error, "retry-after")


def error_status(error: BaseException) -> int | None:
    for holder in (error, getattr(error, "response", None)):
        for attr in ("status_code", "status", "http_status"):
            value = getattr(holder, attr, None)
            if isinstance(value, bool) or not isinstance(value, int):
                continue
            return value
    return None


def is_connection_error(error: BaseException) -> bool:
    if isinstance(error, (ConnectionError, TimeoutError)):
        return True
    return type(error).__name__ in {
        "APIConnectionError",
        "APITimeoutError",
        "APIConnectionTimeoutError",
        "ConnectError",
        "ConnectTimeout",
        "ReadTimeout",
        "RemoteProtocolError",
    }


def is_529_error(error: BaseException) -> bool:
    return error_status(error) == 529 or OVERLOADED_ERROR_MARKER in str(error)


def parse_max_tokens_context_overflow(error: BaseException) -> tuple[int, int, int] | None:
    if error_status(error) != 400:
        return None
    match = _CONTEXT_OVERFLOW.search(str(error))
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def should_retry(error: BaseException) -> bool:
    if OVERLOADED_ERROR_MARKER in str(error):
        return True

    if parse_max_tokens_context_overflow(error) is not None:
        return True

    should = (_header(error, "x-should-retry") or "").strip().lower()
    if should == "true":
        return True
    if should == "false":
        return False

    if is_connection_error(error):
        return True

    status = error_status(error)
    if status is None:
        return False
    if status in (408, 409, 429, 401):
        return True
    if status == 403 and _REVOKED_OAUTH in str(error):
        return True
    return status >= 500


def get_retry_delay(
    attempt: int,
    retry_after_header: str | None = None,
    max_delay_ms: int = DEFAULT_MAX_DELAY_MS,
    rand: Callable[[], float] = random.random,
) -> float:
    if retry_after_header:
        seconds = js_parse_int(retry_after_header)
        if seconds is not None:
            return seconds * 1000

    doublings: int = int(2 ** (attempt - 1))
    base_delay = min(BASE_DELAY_MS * doublings, max_delay_ms)
    return base_delay + rand() * JITTER_FACTOR * base_delay


async def _default_sleep(delay_ms: float) -> None:
    import asyncio

    await asyncio.sleep(delay_ms / 1000)


async def with_retry(
    operation: Callable[[int, RetryContext], Awaitable[T]],
    options: RetryOptions,
) -> T:
    max_retries = options.max_retries
    sleep = options.sleep or _default_sleep
    consecutive_529 = options.initial_consecutive_529_errors
    context = RetryContext(model=options.model)
    last_error: BaseException | None = None

    attempt = 1
    while attempt <= max_retries + 1:
        if options.is_cancelled is not None and options.is_cancelled():
            raise CannotRetryError(last_error, context)

        try:
            return await operation(attempt, context)
        except (CannotRetryError, FallbackTriggeredError):
            raise
        except Exception as error:
            last_error = error

            if is_529_error(error):
                consecutive_529 += 1
                if consecutive_529 >= MAX_529_RETRIES and options.fallback_model:
                    logger.info(
                        "Falling back from %s to %s after %d consecutive overloads",
                        options.model, options.fallback_model, consecutive_529,
                    )
                    raise FallbackTriggeredError(options.model, options.fallback_model) from error

            if attempt > max_retries:
                raise CannotRetryError(error, context) from error

            if not should_retry(error):
                raise CannotRetryError(error, context) from error

            overflow = parse_max_tokens_context_overflow(error)
            if overflow is not None:
                input_tokens, _requested, context_limit = overflow
                available = max(0, context_limit - input_tokens - CONTEXT_OVERFLOW_SAFETY_BUFFER)
                if available < FLOOR_OUTPUT_TOKENS:
                    raise
                context = replace(
                    context,
                    max_tokens_override=max(
                        FLOOR_OUTPUT_TOKENS, available, options.thinking_budget_tokens + 1
                    ),
                )
                attempt += 1
                continue

            delay_ms = get_retry_delay(attempt, get_retry_after(error), rand=options.random)
            if options.on_notice is not None:
                options.on_notice(
                    RetryNotice(error=error, delay_ms=delay_ms, attempt=attempt, max_retries=max_retries)
                )
            logger.info(
                "Attempt %d/%d failed (%s); retrying in %.0f ms",
                attempt, max_retries + 1, type(error).__name__, delay_ms,
            )
            await sleep(delay_ms)
            attempt += 1

    raise CannotRetryError(last_error, context)


__all__ = [
    "BASE_DELAY_MS",
    "CONTEXT_OVERFLOW_SAFETY_BUFFER",
    "DEFAULT_MAX_DELAY_MS",
    "DEFAULT_MAX_RETRIES",
    "FLOOR_OUTPUT_TOKENS",
    "JITTER_FACTOR",
    "MAX_529_RETRIES",
    "OVERLOADED_ERROR_MARKER",
    "CannotRetryError",
    "FallbackTriggeredError",
    "RetryContext",
    "RetryNotice",
    "RetryOptions",
    "error_status",
    "get_retry_after",
    "get_retry_delay",
    "is_529_error",
    "is_connection_error",
    "js_parse_int",
    "parse_max_tokens_context_overflow",
    "should_retry",
    "with_retry",
]
