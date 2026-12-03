"""Daily guard tests. A fake 'now' controls the date; no real API calls."""

import json
from datetime import UTC, datetime

import pytest

from redteam_lab.llm.daily_guard import DailyGuard
from redteam_lab.llm.retry import QuotaExhaustedError

LIMITS = {
    "groq-model": {"rpd": 10, "tpd": 1000},
    "gemini-model": {"rpd": 10, "tpd": None},
}
TZ = {"groq": "UTC", "gemini": "America/Los_Angeles"}


def at(text):
    """A fixed UTC moment, e.g. at('2026-12-03T12:00')."""
    return lambda: datetime.fromisoformat(text).replace(tzinfo=UTC)


def write_log(path, records):
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


def rec(time, provider="groq", model="groq-model", tokens=10, cached=False):
    return {
        "time": time,
        "provider": provider,
        "model": model,
        "input_tokens": tokens,
        "output_tokens": 0,
        "cached": cached,
    }


def test_allows_calls_under_90_percent():
    guard = DailyGuard(LIMITS, TZ, 0.9, now=at("2026-12-03T12:00"))
    for _ in range(8):
        guard.check("groq", "groq-model", 10)
        guard.record("groq", "groq-model", 10)
    guard.check("groq", "groq-model", 10)  # 9th request: 9 <= 9, still allowed


def test_blocks_request_that_would_pass_90_percent():
    guard = DailyGuard(LIMITS, TZ, 0.9, now=at("2026-12-03T12:00"))
    for _ in range(9):
        guard.record("groq", "groq-model", 1)
    with pytest.raises(QuotaExhaustedError, match="daily quota exhausted for groq/groq-model"):
        guard.check("groq", "groq-model", 1)  # 10th would be > 9


def test_blocks_on_tokens_per_day():
    guard = DailyGuard(LIMITS, TZ, 0.9, now=at("2026-12-03T12:00"))
    guard.record("groq", "groq-model", 850)
    with pytest.raises(QuotaExhaustedError, match="tokens"):
        guard.check("groq", "groq-model", 100)  # 850 + 100 > 900


def test_counts_earlier_runs_from_log_and_skips_cached(tmp_path):
    log = tmp_path / "usage.jsonl"
    write_log(
        log,
        [rec("2026-12-03T01:00:00+00:00")] * 9
        + [rec("2026-12-03T02:00:00+00:00", cached=True)] * 50,
    )
    guard = DailyGuard(LIMITS, TZ, 0.9, log_file=log, now=at("2026-12-03T12:00"))
    assert guard.usage_today("groq", "groq-model")["requests"] == 9
    with pytest.raises(QuotaExhaustedError):
        guard.check("groq", "groq-model", 1)


def test_groq_day_resets_at_utc_midnight(tmp_path):
    log = tmp_path / "usage.jsonl"
    write_log(log, [rec("2026-12-03T23:30:00+00:00")] * 9)
    guard = DailyGuard(LIMITS, TZ, 0.9, log_file=log, now=at("2026-12-04T00:10"))
    assert guard.usage_today("groq", "groq-model")["requests"] == 0
    guard.check("groq", "groq-model", 1)  # new UTC day: allowed


def test_gemini_day_follows_pacific_time(tmp_path):
    # 2026-12-04 05:00 UTC is still 2026-12-03 21:00 in Pacific time (UTC-8 in December).
    log = tmp_path / "usage.jsonl"
    write_log(log, [rec("2026-12-03T20:00:00+00:00", provider="gemini", model="gemini-model")] * 9)
    guard = DailyGuard(LIMITS, TZ, 0.9, log_file=log, now=at("2026-12-04T05:00"))
    assert guard.usage_today("gemini", "gemini-model")["requests"] == 9  # same Pacific day
    with pytest.raises(QuotaExhaustedError):
        guard.check("gemini", "gemini-model", 1)

    later = DailyGuard(LIMITS, TZ, 0.9, log_file=log, now=at("2026-12-04T08:30"))
    assert later.usage_today("gemini", "gemini-model")["requests"] == 0  # new Pacific day


def test_no_token_limit_means_only_requests_are_checked():
    guard = DailyGuard(LIMITS, TZ, 0.9, now=at("2026-12-03T12:00"))
    guard.check("gemini", "gemini-model", 10**9)  # tpd is None: huge estimate is fine


def test_unknown_model_is_not_limited():
    guard = DailyGuard(LIMITS, TZ, 0.9, now=at("2026-12-03T12:00"))
    guard.check("groq", "some-other-model", 10**9)


def test_broken_log_lines_are_ignored(tmp_path):
    log = tmp_path / "usage.jsonl"
    log.write_text("not json\n" + json.dumps(rec("2026-12-03T01:00:00+00:00")) + "\n")
    guard = DailyGuard(LIMITS, TZ, 0.9, log_file=log, now=at("2026-12-03T12:00"))
    assert guard.usage_today("groq", "groq-model")["requests"] == 1
