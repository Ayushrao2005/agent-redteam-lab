"""A per-model rate limiter for requests (RPM), tokens (TPM) and, where a model has one,
output tokens (OTPM) per minute.

Retries handle 429s after they happen. The limiter tries to stop them
happening at all, by spacing our own requests out.

How it works (a "sliding window"): for each model we remember every request
sent in the last 60 seconds and how many tokens it used. Before a new request
we check both limits; if either would be broken, we sleep until the oldest
request is more than 60 seconds old, and check again.

Tokens are only known after the call, so:
  1. wait(model, estimated_tokens, max_output_tokens) reserves an estimate and returns a
     ticket (the output reservation is max_tokens, the most the reply can use),
  2. record_usage(ticket, real_tokens, real_output_tokens) replaces it with the real counts.

OTPM: Groq's free tier caps some models' output tokens per minute (qwen/qwen3.8-27b: 1,000)
and rejects any single request whose max_tokens is above that cap ("request too large").
We raise RequestTooLargeError for such a request before sending it.
"""

import json
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from redteam_lab.llm.retry import RequestTooLargeError

WINDOW_SECONDS = 60.0


@dataclass
class Ticket:
    """One request in the window: when it was sent and how many tokens it used."""

    sent_at: float
    tokens: int
    output_tokens: int = 0


class RateLimiter:
    def __init__(
        self,
        limits_for_model: Callable[[str], dict[str, int]],
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        # returns {"rpm": ..., "tpm": ...} and optionally "otpm"
        self._limits_for_model = limits_for_model
        self._clock = clock
        self._sleep = sleep
        self._window: dict[str, deque[Ticket]] = {}

    def wait(self, model: str, estimated_tokens: int = 0, max_output_tokens: int = 0) -> Ticket:
        """Block until one more request of this size is allowed, then reserve it."""
        limits = self._limits_for_model(model)
        otpm = limits.get("otpm")
        if otpm is not None and max_output_tokens > otpm:
            raise RequestTooLargeError(
                f"max_tokens {max_output_tokens} is above the {otpm} output-tokens-per-minute "
                f"limit of {model}; lower max_tokens"
            )
        window = self._window.setdefault(model, deque())

        while True:
            now = self._clock()
            self._forget_old(window, now)
            requests_ok = len(window) + 1 <= limits["rpm"]
            tokens_used = sum(t.tokens for t in window)
            tokens_ok = tokens_used + estimated_tokens <= limits["tpm"]
            if otpm is not None:
                output_used = sum(t.output_tokens for t in window)
                tokens_ok = tokens_ok and output_used + max_output_tokens <= otpm
            # An empty window always lets a request through, even a very large one;
            # otherwise a request bigger than the whole TPM limit would wait forever.
            if (requests_ok and tokens_ok) or not window:
                break
            self._sleep(window[0].sent_at + WINDOW_SECONDS - now)

        ticket = Ticket(sent_at=now, tokens=estimated_tokens, output_tokens=max_output_tokens)
        window.append(ticket)
        return ticket

    @staticmethod
    def record_usage(ticket: Ticket, real_tokens: int, real_output_tokens: int = 0) -> None:
        """Replace the estimates with what the API reported."""
        ticket.tokens = real_tokens
        ticket.output_tokens = real_output_tokens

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
