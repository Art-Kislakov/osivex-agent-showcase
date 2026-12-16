"""Retry policy for API calls (Claude, Google Sheets). One place, predictable, visible
in the log. Each API gets a RetryPolicy; CLAUDE is the default.

Retried (temporary): 429 rate limit, 5xx / 529 overloaded, timeouts, dropped
connections — at most MAX_RETRIES times, with exponential backoff (2s, 4s, 8s),
honouring a `retry-after` header up to MAX_DELAY.

Never retried (our side is wrong, retrying only burns time): 400 bad request,
401 invalid key, 403 no permission, 404 unknown model. They raise FatalAPIError,
which stops the whole batch with a clear message: every other target would fail
the same way.

The SDK's own retries are switched off (`max_retries=0` on the client) so this is
the only retry layer.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, TypeVar

import anthropic

MAX_RETRIES = 3
BASE_DELAY = 2.0   # seconds; doubles every attempt
MAX_DELAY = 30.0   # cap for backoff and for retry-after

T = TypeVar("T")

FATAL_HINTS = {
    400: "the request was rejected as invalid (check the model name and prompt size)",
    401: "the API key is missing or invalid (check ANTHROPIC_API_KEY in .env)",
    403: "the API key has no permission for this request",
    404: "the model or endpoint was not found (check OSIVEX_MODEL)",
}


class FatalAPIError(RuntimeError):
    """An API error that retrying cannot fix. Stops the batch."""

    def __init__(self, status: int | None, message: str):
        self.status = status
        super().__init__(message)


class RetriesExhausted(RuntimeError):
    """A temporary error that did not go away after MAX_RETRIES retries."""


def _status(e: BaseException) -> int | None:
    return getattr(e, "status_code", None)


def is_retryable(e: BaseException) -> bool:
    if isinstance(e, anthropic.APIConnectionError):  # includes APITimeoutError
        return True
    s = _status(e)
    return s is not None and (s == 429 or s >= 500)


def _retry_after(e: BaseException) -> float | None:
    resp = getattr(e, "response", None)
    raw = resp.headers.get("retry-after") if resp is not None else None
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def delay_for(attempt: int, e: BaseException | None = None) -> float:
    """Seconds to wait before retry number `attempt` (1-based)."""
    hinted = _retry_after(e) if e is not None else None
    base = hinted if hinted is not None else BASE_DELAY * 2 ** (attempt - 1)
    return min(base, MAX_DELAY)


@dataclass(frozen=True)
class RetryPolicy:
    """Which exceptions an API raises, how to read their status, which are temporary."""
    name: str
    errors: tuple[type[BaseException], ...]
    status: Callable[[BaseException], int | None]
    retryable: Callable[[BaseException], bool]
    hints: dict[int, str]


CLAUDE = RetryPolicy("Claude API", (anthropic.APIError,), _status, is_retryable, FATAL_HINTS)


def call_with_retry(fn: Callable[[], T], *, max_retries: int = MAX_RETRIES,
                    sleep: Callable[[float], None] = time.sleep,
                    log: Callable[[str], None] = print,
                    policy: RetryPolicy = CLAUDE) -> T:
    """Call `fn`; retry temporary API errors; raise FatalAPIError on permanent ones."""
    attempt = 0
    while True:
        try:
            return fn()
        except policy.errors as e:
            s = policy.status(e)
            if not policy.retryable(e):
                hint = policy.hints.get(s, "the API refused the request")
                raise FatalAPIError(s, f"{policy.name} error {s}: {hint}. Not retried.") from e
            attempt += 1
            if attempt > max_retries:
                raise RetriesExhausted(
                    f"{policy.name} still failing after {max_retries} retries "
                    f"({type(e).__name__}{f' {s}' if s else ''})") from e
            wait = delay_for(attempt, e)
            log(f"  {policy.name} {type(e).__name__}{f' {s}' if s else ''}; "
                f"retry {attempt}/{max_retries} in {wait:.0f}s")
            sleep(wait)
