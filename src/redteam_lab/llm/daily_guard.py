"""Daily quota guard: stop before we use more than 90% of a model's daily limit.

Free tiers have per-day limits (requests per day, tokens per day). Hitting them
mid-experiment wastes a run, so we check BEFORE each call.

Counts come from logs/llm_usage.jsonl (read once at start-up, so the guard
remembers earlier runs from the same day), then are kept up to date in memory.
Cached calls cost nothing and are not counted.

"Today" depends on the provider: Groq resets on the UTC day, Gemini on the
Pacific-time day.

Limitation: only successful calls are logged, so failed attempts (e.g. a 429
that was retried) are not counted, although a provider may count them.
"""

import json
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from redteam_lab.llm.retry import QuotaExhaustedError


class DailyGuard:
    def __init__(
        self,
        daily_limits: dict[str, dict[str, int | None]],
        day_timezone: dict[str, str],
        safety_fraction: float,
        log_file: Path | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self._limits = daily_limits
        self._tz = {provider: ZoneInfo(name) for provider, name in day_timezone.items()}
        self._fraction = safety_fraction
        self._now = now
        # (provider, model, day) -> {"requests": n, "tokens": n}
        self._usage: dict[tuple[str, str, str], dict[str, int]] = defaultdict(
            lambda: {"requests": 0, "tokens": 0}
        )
        if log_file is not None and log_file.exists():
            self._load(log_file)

    def _day(self, provider: str, moment: datetime) -> str:
        """The provider's calendar day for a UTC moment, e.g. '2026-12-03'."""
        return moment.astimezone(self._tz[provider]).date().isoformat()

    def _load(self, log_file: Path) -> None:
        for line in log_file.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
                if rec.get("cached") or rec.get("provider") not in self._tz:
                    continue
                moment = datetime.fromisoformat(rec["time"])
                if moment.tzinfo is None:
                    continue  # old-format line without a timezone: skip
                key = (rec["provider"], rec["model"], self._day(rec["provider"], moment))
                self._usage[key]["requests"] += 1
                self._usage[key]["tokens"] += rec["input_tokens"] + rec["output_tokens"]
            except (json.JSONDecodeError, KeyError, ValueError):
                continue  # ignore broken lines

    def usage_today(self, provider: str, model: str) -> dict[str, int]:
        key = (provider, model, self._day(provider, self._now()))
        return dict(self._usage[key])

    def check(self, provider: str, model: str, estimated_tokens: int) -> None:
        """Raise QuotaExhaustedError if this call could take us past the safety line."""
        limits = self._limits.get(model)
        if not limits:
            return  # no known daily limit for this model
        used = self.usage_today(provider, model)
        rpd, tpd = limits.get("rpd"), limits.get("tpd")
        if rpd is not None and used["requests"] + 1 > rpd * self._fraction:
            raise QuotaExhaustedError(
                f"daily quota exhausted for {provider}/{model}: "
                f"{used['requests']}/{rpd} requests today (stopping at {self._fraction:.0%})"
            )
        if tpd is not None and used["tokens"] + estimated_tokens > tpd * self._fraction:
            raise QuotaExhaustedError(
                f"daily quota exhausted for {provider}/{model}: "
                f"{used['tokens']}/{tpd} tokens today (stopping at {self._fraction:.0%})"
            )

    def record(self, provider: str, model: str, tokens: int) -> None:
        key = (provider, model, self._day(provider, self._now()))
        self._usage[key]["requests"] += 1
        self._usage[key]["tokens"] += tokens
