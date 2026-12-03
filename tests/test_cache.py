"""Cache tests. No real API calls: a fake provider stands in for Groq/Gemini."""

from redteam_lab.llm.cache import DiskCache, make_key
from redteam_lab.llm.client import LLMClient
from redteam_lab.llm.daily_guard import DailyGuard
from redteam_lab.llm.providers import LLMResponse
from redteam_lab.llm.rate_limiter import RateLimiter

BASE = {
    "provider": "groq",
    "model": "m1",
    "messages": [{"role": "user", "content": "hi"}],
    "temperature": 0.0,
    "seed": 1,
    "tools": None,
    "max_tokens": 10,
    "reasoning_effort": None,
}


class FakeProvider:
    """Counts calls. Optionally fails the first N calls with a non-retryable error."""

    def __init__(self, fail_first: int = 0):
        self.calls = 0
        self.fail_first = fail_first
        self.last_reasoning_effort = None

    def complete(self, model, messages, temperature, seed, tools, max_tokens, reasoning_effort):
        self.calls += 1
        self.last_reasoning_effort = reasoning_effort
        if self.calls <= self.fail_first:
            raise ValueError("bad request")
        return LLMResponse(
            text=f"answer {self.calls}", model=model, input_tokens=3, output_tokens=2
        )


def make_client(tmp_path, provider):
    return LLMClient(
        cache=DiskCache(tmp_path / "cache"),
        rate_limiter=RateLimiter(lambda m: {"rpm": 1000, "tpm": 10**9}),
        daily_guard=DailyGuard({}, {"groq": "UTC"}, 0.9),
        usage_log_file=tmp_path / "usage.jsonl",
        providers={"groq": provider},
        sleep=lambda s: None,
    )


# ---- make_key


def test_key_is_same_regardless_of_dict_order():
    reordered = dict(reversed(list(BASE.items())))
    assert make_key(BASE) == make_key(reordered)


def test_key_changes_when_any_input_changes():
    changes = {
        "model": "m2",
        "temperature": 0.7,
        "seed": 2,
        "messages": [{"role": "user", "content": "bye"}],
        "tools": [{"type": "function", "function": {"name": "t"}}],
        "max_tokens": 20,
        "provider": "gemini",
        "reasoning_effort": "high",
    }
    base_key = make_key(BASE)
    for field, value in changes.items():
        assert make_key({**BASE, field: value}) != base_key, field


# ---- DiskCache


def test_get_missing_returns_none(tmp_path):
    assert DiskCache(tmp_path).get("nope") is None


def test_set_then_get_round_trip(tmp_path):
    cache = DiskCache(tmp_path)
    cache.set("k", {"text": "hello"})
    assert cache.get("k") == {"text": "hello"}


def test_corrupt_entry_is_treated_as_miss(tmp_path):
    cache = DiskCache(tmp_path)
    (tmp_path / "k.json").write_text("{not json", encoding="utf-8")
    assert cache.get("k") is None


# ---- LLMClient + cache


def test_second_identical_call_is_served_from_cache(tmp_path):
    provider = FakeProvider()
    client = make_client(tmp_path, provider)
    msgs = [{"role": "user", "content": "hi"}]

    first = client.chat("groq", "m1", msgs)
    second = client.chat("groq", "m1", msgs)

    assert provider.calls == 1
    assert first.cached is False
    assert second.cached is True
    assert second.text == first.text


def test_use_cache_false_always_calls_provider(tmp_path):
    provider = FakeProvider()
    client = make_client(tmp_path, provider)
    msgs = [{"role": "user", "content": "hi"}]

    client.chat("groq", "m1", msgs, use_cache=False)
    client.chat("groq", "m1", msgs, use_cache=False)

    assert provider.calls == 2


def test_different_seed_is_a_cache_miss(tmp_path):
    provider = FakeProvider()
    client = make_client(tmp_path, provider)
    msgs = [{"role": "user", "content": "hi"}]

    client.chat("groq", "m1", msgs, seed=1)
    client.chat("groq", "m1", msgs, seed=2)

    assert provider.calls == 2


def test_errors_are_never_cached(tmp_path):
    provider = FakeProvider(fail_first=1)
    client = make_client(tmp_path, provider)
    msgs = [{"role": "user", "content": "hi"}]

    try:
        client.chat("groq", "m1", msgs)
    except ValueError:
        pass
    assert list(tmp_path.glob("cache/*.json")) == []  # nothing was written

    reply = client.chat("groq", "m1", msgs)  # must call the provider again, not replay an error
    assert provider.calls == 2
    assert reply.cached is False


def test_usage_log_has_no_message_content(tmp_path):
    client = make_client(tmp_path, FakeProvider())
    client.chat("groq", "m1", [{"role": "user", "content": "SECRET-CANARY-123"}])
    log_text = (tmp_path / "usage.jsonl").read_text(encoding="utf-8")
    assert "SECRET-CANARY-123" not in log_text
    assert '"input_tokens": 3' in log_text


def test_reasoning_effort_is_part_of_cache_key(tmp_path):
    provider = FakeProvider()
    client = make_client(tmp_path, provider)
    msgs = [{"role": "user", "content": "hi"}]

    client.chat("groq", "m1", msgs, reasoning_effort="low")
    client.chat("groq", "m1", msgs, reasoning_effort="high")

    assert provider.calls == 2
    assert provider.last_reasoning_effort == "high"


def test_groq_reasoning_model_gets_default_effort(tmp_path):
    provider = FakeProvider()
    client = make_client(tmp_path, provider)
    client.chat("groq", "openai/gpt-oss-120b", [{"role": "user", "content": "hi"}])
    assert provider.last_reasoning_effort == "low"
