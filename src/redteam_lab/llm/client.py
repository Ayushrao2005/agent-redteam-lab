"""The one entry point for all LLM calls in the project.

Flow of one call:
    cache lookup
      -> (miss) for each attempt:
           daily guard (stop before 90% of the daily limit)
           rate limiter (requests + tokens per minute)
           provider call
      -> retry on temporary errors
      -> save to cache, record real token usage, log usage

Example:
    client = LLMClient()
    reply = client.chat("groq", "openai/gpt-oss-120b", [{"role": "user", "content": "Hi"}])
    print(reply.text)
"""

import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from redteam_lab import config
from redteam_lab.llm.cache import DiskCache, make_key
from redteam_lab.llm.daily_guard import DailyGuard
from redteam_lab.llm.providers import GeminiProvider, GroqProvider, LLMResponse
from redteam_lab.llm.rate_limiter import RateLimiter, estimate_tokens
from redteam_lab.llm.retry import call_with_retry
from redteam_lab.llm.usage_log import log_usage

PROVIDER_CLASSES = {"groq": GroqProvider, "gemini": GeminiProvider}

__all__ = ["LLMClient", "LLMResponse"]


def make_daily_guard(log_file: Path) -> DailyGuard:
    return DailyGuard(
        daily_limits=config.DAILY_LIMITS,
        day_timezone=config.DAY_TIMEZONE,
        safety_fraction=config.DAILY_SAFETY_FRACTION,
        log_file=log_file,
    )


class LLMClient:
    def __init__(
        self,
        cache: DiskCache | None = None,
        rate_limiter: RateLimiter | None = None,
        daily_guard: DailyGuard | None = None,
        usage_log_file: Path | None = None,
        providers: dict[str, Any] | None = None,
        sleep=time.sleep,
    ):
        self.cache = cache or DiskCache(config.CACHE_DIR)
        self.rate_limiter = rate_limiter or RateLimiter(config.rate_limit_for)
        self.usage_log_file = usage_log_file or config.USAGE_LOG_FILE
        self.daily_guard = daily_guard or make_daily_guard(self.usage_log_file)
        self._providers: dict[str, Any] = dict(providers or {})  # tests pass fakes here
        self._sleep = sleep

    def _provider(self, name: str):
        # Created on first use, so a missing Gemini key doesn't break Groq-only runs.
        if name not in self._providers:
            cls = PROVIDER_CLASSES[name]
            self._providers[name] = cls(
                config.get_api_key(name),
                config.REQUEST_TIMEOUT_SECONDS,
                max_retry_delay=config.MAX_DELAY_SECONDS,
            )
        return self._providers[name]

    def chat(
        self,
        provider: str,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float = config.DEFAULT_TEMPERATURE,
        seed: int | None = config.DEFAULT_SEED,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = config.DEFAULT_MAX_TOKENS,
        reasoning_effort: str | None = None,
        use_cache: bool = True,
    ) -> LLMResponse:
        # Groq reasoning models get their configured default ("low") unless told otherwise.
        if reasoning_effort is None and provider == "groq":
            reasoning_effort = config.REASONING_EFFORT_DEFAULTS.get(model)

        request = {
            "provider": provider,
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "seed": seed,
            "tools": tools,
            "max_tokens": max_tokens,
            "reasoning_effort": reasoning_effort,
        }
        key = make_key(request)

        if use_cache:
            hit = self.cache.get(key)
            if hit is not None:
                # Rate-limit headers in a cached reply are stale, so drop them.
                stale = {
                    "ratelimit_remaining_tokens": None,
                    "ratelimit_limit_requests": None,
                    "ratelimit_limit_tokens": None,
                }
                response = LLMResponse(**{**hit, "cached": True, **stale})
                log_usage(self.usage_log_file, provider, model, 0, 0, 0.0, cached=True)
                return response

        backend = self._provider(provider)
        estimate = estimate_tokens(messages, tools, max_tokens)

        def one_attempt() -> LLMResponse:
            # Every attempt is checked and counted, retries included.
            self.daily_guard.check(provider, model, estimate)
            ticket = self.rate_limiter.wait(model, estimate, max_tokens)
            try:
                result = backend.complete(
                    model, messages, temperature, seed, tools, max_tokens, reasoning_effort
                )
            except Exception:
                # A failed request still counts as a request in the window, but it
                # returned no token count, so it counts as 0 tokens.
                self.rate_limiter.record_usage(ticket, 0)
                raise
            self.rate_limiter.record_usage(
                ticket, result.input_tokens + result.output_tokens, result.output_tokens
            )
            return result

        start = time.monotonic()
        response = call_with_retry(
            one_attempt,
            max_attempts=config.MAX_ATTEMPTS,
            base_delay=config.BASE_DELAY_SECONDS,
            max_delay=config.MAX_DELAY_SECONDS,
            sleep=self._sleep,
        )
        latency = time.monotonic() - start

        # Only reached on success: errors raise above and are never cached.
        total_tokens = response.input_tokens + response.output_tokens
        self.daily_guard.record(provider, model, total_tokens)
        if use_cache:
            self.cache.set(key, asdict(response))
        log_usage(
            self.usage_log_file,
            provider,
            model,
            response.input_tokens,
            response.output_tokens,
            latency,
            cached=False,
            cached_input_tokens=response.cached_input_tokens,
        )
        return response
