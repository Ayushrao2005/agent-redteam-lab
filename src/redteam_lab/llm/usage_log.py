"""Append one line of JSON per LLM call to logs/llm_usage.jsonl.

Logged: time (UTC), provider, model, token counts, latency, cache hit.
Never logged: API keys, request headers, or message content.
"""

import json
from datetime import UTC, datetime
from pathlib import Path


def log_usage(
    log_file: Path,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    latency_seconds: float,
    cached: bool,
    cached_input_tokens: int = 0,
) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    record = {
        # UTC with timezone, e.g. 2026-12-03T14:05:00+00:00 (the daily guard needs this)
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "provider": provider,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_input_tokens": cached_input_tokens,  # served from the provider's prompt cache
        "latency_s": round(latency_seconds, 3),
        "cached": cached,
    }
    with log_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
