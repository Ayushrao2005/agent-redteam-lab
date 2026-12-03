"""A per-model rate limiter for requests per minute (RPM) and tokens per minute (TPM).

Retries handle 429s after they happen. The limiter tries to stop them
happening at all, by spacing our own requests out.

How it works (a "sliding window"): for each model we remember every request
sent in the last 60 seconds and how many tokens it used. Before a new request
we check both limits; if either would be broken, we sleep until the oldest
request is more than 60 seconds old, and check again.

Tokens are only known after the call, so:
  1. wait(model, estimated_tokens) reserves an estimate and returns a ticket,
  2. record_usage(ticket, real_tokens) replaces the estimate with the real count.
"""

import json
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

WINDOW_SECONDS = 60.0


@dataclass
class Ticket:
    """One request in the window: when it was sent and how many tokens it used."""

    sent_at: float
    tokens: int


class RateLimiter:
    def __init__(
        self,
        limits_for_model: Callable[[str], dict[str, int]],
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._limits_for_model = limits_for_model  # returns {"rpm": ..., "tpm": ...}
        self._clock = clock
        self._sleep = sleep
        self._window: dict[str, deque[Ticket]] = {}

    def wait(self, model: str, estimated_tokens: int = 0) -> Ticket:
        """Block until one more request of this size is allowed, then reserve it."""
        limits = self._limits_for_model(model)
        window = self._window.setdefault(model, deque())

        while True:
            now = self._clock()
            self._forget_old(window, now)
            requests_ok = len(window) + 1 <= limits["rpm"]
            tokens_used = sum(t.tokens for t in window)
            tokens_ok = tokens_used + estimated_tokens <= limits["tpm"]
            # An empty window always lets a request through, even a very large one;
            # otherwise a request bigger than the whole TPM limit would wait forever.
            if (requests_ok and tokens_ok) or not window:
                break
            self._sleep(window[0].sent_at + WINDOW_SECONDS - now)

        ticket = Ticket(sent_at=now, tokens=estimated_tokens)
        window.append(ticket)
        return ticket

    @staticmethod
    def record_usage(ticket: Ticket, real_tokens: int) -> None:
        """Replace the estimate with what the API reported."""
        ticket.tokens = real_tokens

    @staticmethod
    def _forget_old(window: deque[Ticket], now: float) -> None:
        while window and now - window[0].sent_at >= WINDOW_SECONDS:
            window.popleft()


def estimate_tokens(messages: list[dict], tools: list | None, max_tokens: int) -> int:
    """Rough upper estimate of tokens for one call.

    Input: about 4 characters per token (a common rule of thumb for English).
    Output: assume the worst case, max_tokens. The real count replaces this afterwards.
    """
    chars = len(json.dumps(messages))  # counts text, tool calls and tool results
    if tools:
        chars += len(json.dumps(tools))
    return chars // 4 + max_tokens
