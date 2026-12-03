"""Retry with exponential backoff.

Only `RetryableError` is retried. The provider adapters raise it for
429 (rate limit), timeouts and 5xx (server errors). Anything else, such as
400 (bad request) or 401 (bad key), is raised straight away: retrying it
would fail again and waste quota.
"""

import random
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


class RetryableError(Exception):
    """A temporary failure that is worth retrying.

    retry_after: seconds the server asked us to wait (from Retry-After), or None.
    """

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class QuotaExhaustedError(Exception):
    """The free-tier quota is used up (per-day limit, or a very long wait was asked).

    Deliberately NOT a RetryableError: retrying cannot help until the quota resets,
    so the run should stop with this clear message instead of looping.
    """


class RequestTooLargeError(Exception):
    """One request is bigger than a per-minute limit allows, e.g. max_tokens 1024 on a model
    with a 1,000 output-tokens-per-minute (OTPM) limit.

    Deliberately NOT a RetryableError: the same request can never fit, so retrying only
    wastes time. The fix is a smaller request (lower max_tokens).
    """


def backoff_delay(attempt: int, base: float, maximum: float) -> float:
    """Delay before retry number `attempt` (1, 2, 3...): base * 2^(attempt-1), plus jitter.

    Jitter (a small random extra) stops many clients retrying at the same moment.
    """
    delay = base * (2 ** (attempt - 1))
    delay += random.uniform(0, base)
    return min(delay, maximum)


def call_with_retry(
    fn: Callable[[], T],
    max_attempts: int,
    base_delay: float,
    max_delay: float,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Call fn(). On RetryableError, wait and try again, up to max_attempts in total."""
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except RetryableError as err:
            if attempt == max_attempts:
                raise
            if err.retry_after is not None:
                # The server told us how long to wait: respect it (still capped).
                delay = min(err.retry_after, max_delay)
            else:
                delay = backoff_delay(attempt, base_delay, max_delay)
            sleep(delay)
    raise AssertionError("unreachable")
