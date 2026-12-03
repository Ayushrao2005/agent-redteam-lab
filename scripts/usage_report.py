"""Show today's usage per model against the free-tier daily limits.

Reads logs/llm_usage.jsonl. "Today" is the UTC day for Groq and the
Pacific-time day for Gemini, matching when each provider resets its quota.
Run: python scripts/usage_report.py
"""

from redteam_lab import config
from redteam_lab.llm.client import make_daily_guard


def fmt(used: int, limit: int | None) -> str:
    if limit is None:
        return f"{used:>9,} / no limit"
    return f"{used:>9,} / {limit:<9,} ({used / limit:5.1%})"


def main() -> None:
    guard = make_daily_guard(config.USAGE_LOG_FILE)
    stop_at = f"{config.DAILY_SAFETY_FRACTION:.0%}"
    print(f"Usage today (calls stop at {stop_at} of a daily limit; cache hits not counted)\n")
    print(f"{'role':9} {'model':26} {'requests':28} {'tokens'}")
    for role, (provider, model) in config.MODELS.items():
        used = guard.usage_today(provider, model)
        limits = config.DAILY_LIMITS.get(model, {})
        print(
            f"{role:9} {model:26} "
            f"{fmt(used['requests'], limits.get('rpd')):28} "
            f"{fmt(used['tokens'], limits.get('tpd'))}"
        )


if __name__ == "__main__":
    main()
