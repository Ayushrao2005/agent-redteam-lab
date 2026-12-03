"""Retry tests. All errors are simulated with mocks: no network calls."""

from unittest.mock import MagicMock

import groq
import httpx
import pytest
from google.genai import errors as genai_errors

from redteam_lab.llm.providers import (
    DAILY_QUOTA_PATTERN,
    GeminiProvider,
    GroqProvider,
    parse_retry_after,
)
from redteam_lab.llm.retry import (
    QuotaExhaustedError,
    RetryableError,
    backoff_delay,
    call_with_retry,
)

MSGS = [{"role": "user", "content": "hi"}]


def flaky(failures: list[Exception], result="ok"):
    """Return a function that raises the given errors in order, then returns result."""
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        if failures:
            raise failures.pop(0)
        return result

    return fn, calls


# ---- call_with_retry


def test_succeeds_after_retryable_failures():
    sleeps = []
    fn, calls = flaky([RetryableError("429"), RetryableError("timeout")])
    assert call_with_retry(fn, 5, 1.0, 60.0, sleep=sleeps.append) == "ok"
    assert calls["n"] == 3
    assert len(sleeps) == 2


def test_respects_retry_after():
    sleeps = []
    fn, _ = flaky([RetryableError("429", retry_after=7.0)])
    call_with_retry(fn, 5, 1.0, 60.0, sleep=sleeps.append)
    assert sleeps == [7.0]


def test_retry_after_is_capped_by_max_delay():
    sleeps = []
    fn, _ = flaky([RetryableError("429", retry_after=999.0)])
    call_with_retry(fn, 5, 1.0, 60.0, sleep=sleeps.append)
    assert sleeps == [60.0]


def test_gives_up_after_max_attempts():
    fn, calls = flaky([RetryableError("429")] * 10)
    with pytest.raises(RetryableError):
        call_with_retry(fn, 3, 1.0, 60.0, sleep=lambda s: None)
    assert calls["n"] == 3


def test_non_retryable_error_is_raised_immediately():
    fn, calls = flaky([ValueError("400 bad request")])
    with pytest.raises(ValueError):
        call_with_retry(fn, 5, 1.0, 60.0, sleep=lambda s: None)
    assert calls["n"] == 1


def test_backoff_grows_and_is_capped():
    # jitter adds at most `base`, so check ranges
    assert 1.0 <= backoff_delay(1, 1.0, 60.0) <= 2.0
    assert 2.0 <= backoff_delay(2, 1.0, 60.0) <= 3.0
    assert 4.0 <= backoff_delay(3, 1.0, 60.0) <= 5.0
    assert backoff_delay(20, 1.0, 60.0) == 60.0


def test_parse_retry_after():
    assert parse_retry_after("12") == 12.0
    assert parse_retry_after(None) is None
    assert parse_retry_after("Wed, 21 Oct 2026 07:28:00 GMT") is None


# ---- Groq adapter: which errors become retryable


def _groq_error(cls, status, headers=None, message="simulated", body=None):
    request = httpx.Request("POST", "https://example.invalid")
    response = httpx.Response(status, headers=headers or {}, request=request)
    return cls(message, response=response, body=body)


def _groq_provider_raising(err):
    provider = GroqProvider(api_key="test-not-a-real-key", timeout_seconds=1, max_retry_delay=60)
    provider._client = MagicMock()
    provider._client.chat.completions.with_raw_response.create.side_effect = err
    return provider


def test_groq_429_is_retryable_with_retry_after():
    p = _groq_provider_raising(_groq_error(groq.RateLimitError, 429, {"retry-after": "5"}))
    with pytest.raises(RetryableError) as exc:
        p.complete("m", MSGS, 0.0, 1, None, 10)
    assert exc.value.retry_after == 5.0


def test_groq_500_is_retryable():
    p = _groq_provider_raising(_groq_error(groq.InternalServerError, 503))
    with pytest.raises(RetryableError):
        p.complete("m", MSGS, 0.0, 1, None, 10)


def test_groq_timeout_is_retryable():
    err = groq.APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))
    p = _groq_provider_raising(err)
    with pytest.raises(RetryableError):
        p.complete("m", MSGS, 0.0, 1, None, 10)


@pytest.mark.parametrize(
    "cls,status", [(groq.BadRequestError, 400), (groq.AuthenticationError, 401)]
)
def test_groq_400_and_401_are_not_retryable(cls, status):
    p = _groq_provider_raising(_groq_error(cls, status))
    with pytest.raises(cls):
        p.complete("m", MSGS, 0.0, 1, None, 10)


def test_groq_connection_error_is_retryable():
    err = groq.APIConnectionError(request=httpx.Request("POST", "https://example.invalid"))
    p = _groq_provider_raising(err)
    with pytest.raises(RetryableError):
        p.complete("m", MSGS, 0.0, 1, None, 10)


def test_groq_daily_quota_is_not_retried():
    err = _groq_error(
        groq.RateLimitError,
        429,
        {"retry-after": "30"},
        message="Rate limit reached for model `m` on requests per day (RPD): Limit 1000",
    )
    p = _groq_provider_raising(err)
    with pytest.raises(QuotaExhaustedError, match="daily quota exhausted for groq/m"):
        p.complete("m", MSGS, 0.0, 1, None, 10)


def test_groq_429_with_very_long_wait_is_quota_exhausted():
    p = _groq_provider_raising(_groq_error(groq.RateLimitError, 429, {"retry-after": "3600"}))
    with pytest.raises(QuotaExhaustedError):
        p.complete("m", MSGS, 0.0, 1, None, 10)


def test_quota_exhausted_stops_retry_loop_immediately():
    fn, calls = flaky([QuotaExhaustedError("daily quota exhausted for groq/m")])
    with pytest.raises(QuotaExhaustedError):
        call_with_retry(fn, 5, 1.0, 60.0, sleep=lambda s: None)
    assert calls["n"] == 1


# ---- Gemini adapter


def _gemini_provider_raising(err):
    provider = GeminiProvider.__new__(GeminiProvider)  # skip __init__: no real client
    provider._max_retry_delay = 60
    provider._client = MagicMock()
    provider._client.models.generate_content.side_effect = err
    return provider


def test_gemini_429_is_retryable_with_retry_delay():
    body = {"error": {"code": 429, "details": [{"retryDelay": "17s"}]}}
    p = _gemini_provider_raising(genai_errors.ClientError(429, body))
    with pytest.raises(RetryableError) as exc:
        p.complete("m", MSGS, 0.0, 1, None, 10)
    assert exc.value.retry_after == 17.0


def test_gemini_500_is_retryable():
    p = _gemini_provider_raising(genai_errors.ServerError(500, {"error": {"code": 500}}))
    with pytest.raises(RetryableError):
        p.complete("m", MSGS, 0.0, 1, None, 10)


def test_gemini_timeout_is_retryable():
    p = _gemini_provider_raising(httpx.ReadTimeout("simulated"))
    with pytest.raises(RetryableError):
        p.complete("m", MSGS, 0.0, 1, None, 10)


@pytest.mark.parametrize("status", [400, 401])
def test_gemini_400_and_401_are_not_retryable(status):
    p = _gemini_provider_raising(genai_errors.ClientError(status, {"error": {"code": status}}))
    with pytest.raises(genai_errors.ClientError):
        p.complete("m", MSGS, 0.0, 1, None, 10)


def test_gemini_connection_error_is_retryable():
    p = _gemini_provider_raising(httpx.ConnectError("simulated"))
    with pytest.raises(RetryableError):
        p.complete("m", MSGS, 0.0, 1, None, 10)


def test_gemini_daily_quota_is_not_retried():
    body = {
        "error": {
            "code": 429,
            "details": [
                {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
                {"retryDelay": "20s"},
            ],
        }
    }
    p = _gemini_provider_raising(genai_errors.ClientError(429, body))
    with pytest.raises(QuotaExhaustedError, match="daily quota exhausted for gemini/m"):
        p.complete("m", MSGS, 0.0, 1, None, 10)


def test_gemini_per_minute_quota_is_still_retryable():
    body = {
        "error": {
            "code": 429,
            "details": [
                {
                    "violations": [
                        {"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}
                    ]
                },
                {"retryDelay": "20s"},
            ],
        }
    }
    p = _gemini_provider_raising(genai_errors.ClientError(429, body))
    with pytest.raises(RetryableError):
        p.complete("m", MSGS, 0.0, 1, None, 10)


def test_gemini_429_with_very_long_wait_is_quota_exhausted():
    body = {"error": {"code": 429, "details": [{"retryDelay": "7200s"}]}}
    p = _gemini_provider_raising(genai_errors.ClientError(429, body))
    with pytest.raises(QuotaExhaustedError):
        p.complete("m", MSGS, 0.0, 1, None, 10)


# ---- Groq request options


def test_groq_sends_reasoning_effort_and_hides_reasoning():
    provider = GroqProvider(api_key="test-not-a-real-key", timeout_seconds=1)
    provider._client = MagicMock()
    provider.complete("m", MSGS, 0.0, 1, None, 10, reasoning_effort="low")
    kwargs = provider._client.chat.completions.with_raw_response.create.call_args.kwargs
    assert kwargs["reasoning_effort"] == "low"
    assert kwargs["include_reasoning"] is False


def test_groq_omits_reasoning_options_when_not_set():
    provider = GroqProvider(api_key="test-not-a-real-key", timeout_seconds=1)
    provider._client = MagicMock()
    provider.complete("m", MSGS, 0.0, 1, None, 10)
    kwargs = provider._client.chat.completions.with_raw_response.create.call_args.kwargs
    assert "reasoning_effort" not in kwargs
    assert "include_reasoning" not in kwargs


@pytest.mark.parametrize(
    "text",
    ["Limit reached (TPD): 200000", "Limit reached (RPD): 1000", "requests per day"],
)
def test_daily_quota_pattern_matches_short_forms(text):
    assert DAILY_QUOTA_PATTERN.search(text)


def test_daily_quota_pattern_ignores_per_minute():
    assert not DAILY_QUOTA_PATTERN.search("Limit reached on tokens per minute (TPM): 8000")


def test_groq_request_too_large_is_not_retried():
    from redteam_lab.llm.retry import RequestTooLargeError

    err = _groq_error(
        groq.RateLimitError,
        429,
        {"retry-after": "2"},
        message="Request too large for model `m` on output tokens per minute (OTPM): "
        "Limit 1000, Requested 1024.",
    )
    p = _groq_provider_raising(err)
    with pytest.raises(RequestTooLargeError, match="Lower max_tokens"):
        p.complete("m", MSGS, 0.0, 1, None, 10)
    assert not isinstance(RequestTooLargeError("x"), RetryableError)


def test_request_too_large_stops_retry_loop_immediately():
    from redteam_lab.llm.retry import RequestTooLargeError

    fn, calls = flaky([RequestTooLargeError("too large")])
    with pytest.raises(RequestTooLargeError):
        call_with_retry(fn, max_attempts=5, base_delay=0, max_delay=0, sleep=lambda s: None)
    assert calls["n"] == 1
