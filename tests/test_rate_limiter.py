"""Rate limiter tests with a fake clock, so nothing really sleeps."""

import json

from redteam_lab.llm.rate_limiter import RateLimiter, estimate_tokens


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def make_limiter(rpm=1000, tpm=10**9):
    clock = FakeClock()
    limiter = RateLimiter(
        lambda model: {"rpm": rpm, "tpm": tpm}, clock=clock.time, sleep=clock.sleep
    )
    return limiter, clock


# ---- requests per minute


def test_under_the_limit_does_not_sleep():
    limiter, clock = make_limiter(rpm=3)
    for _ in range(3):
        limiter.wait("m")
    assert clock.slept == []


def test_over_request_limit_waits_until_window_frees():
    limiter, clock = make_limiter(rpm=2)
    limiter.wait("m")  # t=0
    clock.now = 10.0
    limiter.wait("m")  # t=10
    clock.now = 20.0
    limiter.wait("m")  # must wait until t=60, when the first request leaves the window
    assert clock.slept == [40.0]


def test_limits_are_per_model():
    limiter, clock = make_limiter(rpm=1)
    limiter.wait("model-a")
    limiter.wait("model-b")
    assert clock.slept == []


# ---- tokens per minute


def test_over_token_limit_waits():
    limiter, clock = make_limiter(tpm=1000)
    limiter.wait("m", estimated_tokens=600)  # t=0
    clock.now = 5.0
    limiter.wait("m", estimated_tokens=600)  # 600 + 600 > 1000: wait until t=60
    assert clock.slept == [55.0]


def test_real_usage_replaces_estimate():
    limiter, clock = make_limiter(tpm=1000)
    ticket = limiter.wait("m", estimated_tokens=900)  # worst-case estimate
    limiter.record_usage(ticket, 100)  # the API said it only used 100
    limiter.wait("m", estimated_tokens=800)  # 100 + 800 <= 1000: no wait
    assert clock.slept == []


def test_waits_until_enough_old_requests_leave():
    limiter, clock = make_limiter(tpm=1000)
    limiter.wait("m", estimated_tokens=400)  # t=0
    clock.now = 30.0
    limiter.wait("m", estimated_tokens=400)  # t=30, total 800
    clock.now = 40.0
    limiter.wait("m", estimated_tokens=500)  # 800 + 500 > 1000: must wait
    assert clock.slept == [20.0]  # at t=60 the window holds 400, and 400 + 500 <= 1000


def test_request_bigger_than_tpm_still_runs_when_window_empty():
    limiter, clock = make_limiter(tpm=1000)
    limiter.wait("m", estimated_tokens=5000)  # would otherwise wait forever
    assert clock.slept == []


def test_estimate_tokens_counts_input_and_max_output():
    msgs = [{"role": "user", "content": "a" * 400}]  # about 100 tokens of text + JSON keys
    estimate = estimate_tokens(msgs, None, max_tokens=50)
    assert estimate == len(json.dumps(msgs)) // 4 + 50
    assert 150 <= estimate < 170


def test_estimate_tokens_includes_tools():
    msgs = [{"role": "user", "content": "hi"}]
    tools = [{"type": "function", "function": {"name": "x" * 400}}]
    assert estimate_tokens(msgs, tools, 0) > estimate_tokens(msgs, None, 0) + 90
