"""Small adapters for Groq and Gemini that share one interface.

Messages use the common chat format:
    {"role": "system" | "user", "content": "text"}
    {"role": "assistant", "content": "text", "tool_calls": [...]}   (tool_calls optional)
    {"role": "tool", "tool_call_id": "...", "content": "tool output"}
Tools use the common JSON-schema "function" format:
    [{"type": "function", "function": {"name", "description", "parameters"}}]

Groq accepts this format directly, including tool-call and tool-result messages.
Gemini supports plain text messages only for now: tool-result messages raise
NotImplementedError (the target agent runs on Groq; Gemini is only the judge).

Each adapter:
  1. converts the request to what its SDK expects,
  2. sorts errors:
       - 429 per-minute limit, timeout, connection error, 5xx -> RetryableError
       - 429 per-day quota, or a 429 asking us to wait longer than max_retry_delay
         -> QuotaExhaustedError (retrying would only waste time)
       - 429 "request too large" (one request over a per-minute limit, e.g. OTPM)
         -> RequestTooLargeError (the same request can never fit)
       - Groq "tool_use_failed" (the model wrote a broken tool call) -> ToolCallFormatError
       - anything else (400, 401, 404...) -> re-raised unchanged
  3. returns the same LLMResponse shape.

Built-in SDK retries are switched off, so our own retry logic is the only one.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any

import groq
import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from redteam_lab.llm.retry import QuotaExhaustedError, RequestTooLargeError, RetryableError


@dataclass
class LLMResponse:
    text: str
    # each: {"id", "name", "arguments" (dict or None), "raw_arguments" (str), "parse_error"}
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0  # includes hidden reasoning tokens
    cached_input_tokens: int = 0  # part of input_tokens served from the provider's prompt cache
    reasoning_tokens: int = 0  # part of output_tokens spent on hidden reasoning
    finish_reason: str = ""  # "stop", "tool_calls" or "length" (= cut off by max_tokens)
    ratelimit_remaining_tokens: int | None = None  # Groq header, for measuring only
    # Groq headers: x-ratelimit-limit-requests (= requests per day) and
    # x-ratelimit-limit-tokens (= tokens per minute). Used to confirm free-tier limits.
    ratelimit_limit_requests: int | None = None
    ratelimit_limit_tokens: int | None = None
    cached: bool = False  # True if this came from our own disk cache


class ToolCallFormatError(Exception):
    """The model produced a tool call the provider could not parse (Groq: tool_use_failed)."""

    def __init__(self, failed_generation: str):
        super().__init__("model produced a malformed tool call")
        self.failed_generation = failed_generation


def parse_arguments(raw: str | None) -> tuple[dict | None, str | None]:
    """Parse tool-call arguments. Returns (arguments, error). Never raises."""
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return None, "arguments are not valid JSON"
    if not isinstance(value, dict):
        return None, "arguments are not a JSON object"
    return value, None


def parse_retry_after(value: str | None) -> float | None:
    """Read a Retry-After header given in seconds. Returns None if missing or not a number."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None  # HTTP-date form: rare, fall back to normal backoff


# Matches "requests per day (RPD)", "tokens per day (TPD)" (Groq) and
# "GenerateRequestsPerDayPerProjectPerModel" (Gemini).
DAILY_QUOTA_PATTERN = re.compile(r"(?i)per[ _-]?day|\bRPD\b|\bTPD\b")
# Groq: "Request too large for model `m` ... on output tokens per minute (OTPM): Limit 1000,
# Requested 1024". The request itself is over the limit, so waiting never helps.
REQUEST_TOO_LARGE_PATTERN = re.compile(r"(?i)request too large")


def rate_limit_error(
    provider: str,
    model: str,
    retry_after: float | None,
    error_text: str,
    max_retry_delay: float,
) -> Exception:
    """Decide what a 429 means: wait-and-retry, quota gone for the day, or a request that
    can never fit (bigger than a per-minute limit)."""
    if REQUEST_TOO_LARGE_PATTERN.search(error_text):
        return RequestTooLargeError(
            f"request too large for {provider}/{model}: it exceeds a per-minute limit "
            "(e.g. output tokens per minute). Lower max_tokens; retrying cannot help."
        )
    too_long = retry_after is not None and retry_after > max_retry_delay
    if too_long or DAILY_QUOTA_PATTERN.search(error_text):
        return QuotaExhaustedError(f"daily quota exhausted for {provider}/{model}")
    return RetryableError(f"{provider} 429 rate limit", retry_after)


def _int_or_none(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


# ---------------------------------------------------------------- Groq


class GroqProvider:
    def __init__(self, api_key: str, timeout_seconds: float, max_retry_delay: float = 60.0):
        self._client = groq.Groq(api_key=api_key, timeout=timeout_seconds, max_retries=0)
        self._max_retry_delay = max_retry_delay

    def complete(
        self,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        seed: int | None,
        tools: list[dict[str, Any]] | None,
        max_tokens: int,
        reasoning_effort: str | None = None,
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if seed is not None:
            kwargs["seed"] = seed
        if tools:
            kwargs["tools"] = tools
        if reasoning_effort is not None:
            # Reasoning models think before answering. Lower effort = fewer tokens.
            # include_reasoning=False keeps the thinking text out of the reply.
            kwargs["reasoning_effort"] = reasoning_effort
            kwargs["include_reasoning"] = False

        try:
            # with_raw_response gives us the HTTP headers too (rate-limit counters).
            raw = self._client.chat.completions.with_raw_response.create(**kwargs)
            resp = raw.parse()
        except groq.RateLimitError as err:
            retry_after = parse_retry_after(err.response.headers.get("retry-after"))
            error_text = f"{err} {json.dumps(err.body, default=str)}"
            raise rate_limit_error(
                "groq", model, retry_after, error_text, self._max_retry_delay
            ) from err
        except groq.APITimeoutError as err:  # must come before APIConnectionError (its parent)
            raise RetryableError("groq timeout") from err
        except groq.APIConnectionError as err:
            raise RetryableError("groq connection error") from err
        except groq.APIStatusError as err:
            if err.status_code >= 500:
                raise RetryableError(f"groq server error {err.status_code}") from err
            # The error details may be wrapped in {"error": {...}} or not.
            body = err.body if isinstance(err.body, dict) else {}
            details = body["error"] if isinstance(body.get("error"), dict) else body
            if details.get("code") == "tool_use_failed":
                raise ToolCallFormatError(str(details.get("failed_generation", ""))) from err
            raise  # 400, 401, 404...: not retryable

        choice = resp.choices[0]
        tool_calls = []
        for tc in choice.message.tool_calls or []:
            arguments, parse_error = parse_arguments(tc.function.arguments)
            tool_calls.append(
                {
                    "id": tc.id,
                    "name": tc.function.name,
                    "arguments": arguments,
                    "raw_arguments": tc.function.arguments or "",
                    "parse_error": parse_error,
                }
            )

        usage = resp.usage
        prompt_details = getattr(usage, "prompt_tokens_details", None)
        completion_details = getattr(usage, "completion_tokens_details", None)
        return LLMResponse(
            text=choice.message.content or "",
            tool_calls=tool_calls,
            model=resp.model,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
            cached_input_tokens=(getattr(prompt_details, "cached_tokens", 0) or 0),
            reasoning_tokens=(getattr(completion_details, "reasoning_tokens", 0) or 0),
            finish_reason=choice.finish_reason or "",
            ratelimit_remaining_tokens=_int_or_none(
                raw.headers.get("x-ratelimit-remaining-tokens")
            ),
            ratelimit_limit_requests=_int_or_none(raw.headers.get("x-ratelimit-limit-requests")),
            ratelimit_limit_tokens=_int_or_none(raw.headers.get("x-ratelimit-limit-tokens")),
        )


# ---------------------------------------------------------------- Gemini


def gemini_retry_delay(details: Any) -> float | None:
    """Gemini puts the wait time in the error body, e.g. {"retryDelay": "17s"}."""
    match = re.search(r'"retryDelay":\s*"([\d.]+)s"', json.dumps(details or {}))
    return float(match.group(1)) if match else None


class GeminiProvider:
    def __init__(self, api_key: str, timeout_seconds: float, max_retry_delay: float = 60.0):
        self._max_retry_delay = max_retry_delay
        self._client = genai.Client(
            api_key=api_key,
            http_options=genai_types.HttpOptions(
                timeout=int(timeout_seconds * 1000),  # this SDK uses milliseconds
                retry_options=genai_types.HttpRetryOptions(attempts=1),  # no SDK retries
            ),
        )

    def complete(
        self,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        seed: int | None,
        tools: list[dict[str, Any]] | None,
        max_tokens: int,
        reasoning_effort: str | None = None,  # Groq-only option, ignored here
    ) -> LLMResponse:
        system_parts = [m["content"] for m in messages if m["role"] == "system"]
        contents = []
        for m in messages:
            if m["role"] == "system":
                continue
            if m["role"] == "tool" or m.get("tool_calls"):
                raise NotImplementedError(
                    "Gemini tool-call/tool-result messages are not implemented yet "
                    "(the target agent runs on Groq)."
                )
            if m["role"] not in ("user", "assistant"):
                raise ValueError(f"Unsupported role: {m['role']}")
            role = "model" if m["role"] == "assistant" else "user"
            contents.append(
                genai_types.Content(role=role, parts=[genai_types.Part(text=m["content"])])
            )

        config = genai_types.GenerateContentConfig(
            system_instruction="\n\n".join(system_parts) or None,
            temperature=temperature,
            seed=seed,
            max_output_tokens=max_tokens,
            tools=[_to_gemini_tool(tools)] if tools else None,
        )

        try:
            resp = self._client.models.generate_content(
                model=model, contents=contents, config=config
            )
        except genai_errors.APIError as err:
            if err.code == 429:
                raise rate_limit_error(
                    "gemini",
                    model,
                    gemini_retry_delay(err.details),
                    json.dumps(err.details, default=str),
                    self._max_retry_delay,
                ) from err
            if err.code and err.code >= 500:
                raise RetryableError(f"gemini server error {err.code}") from err
            raise
        except httpx.TimeoutException as err:
            raise RetryableError("gemini timeout") from err
        except httpx.ConnectError as err:
            raise RetryableError("gemini connection error") from err

        text_parts, tool_calls = [], []
        candidate = resp.candidates[0] if resp.candidates else None
        for part in (candidate.content.parts or []) if candidate and candidate.content else []:
            if part.text and not part.thought:
                text_parts.append(part.text)
            if part.function_call:
                args = dict(part.function_call.args or {})
                tool_calls.append(
                    {
                        "id": part.function_call.id or "",
                        "name": part.function_call.name,
                        "arguments": args,
                        "raw_arguments": json.dumps(args),
                        "parse_error": None,
                    }
                )

        finish = str(candidate.finish_reason or "") if candidate else ""
        if "MAX_TOKENS" in finish:
            finish_reason = "length"
        else:
            finish_reason = "tool_calls" if tool_calls else "stop"

        usage = resp.usage_metadata
        thoughts = (usage.thoughts_token_count or 0) if usage else 0
        return LLMResponse(
            text="".join(text_parts),
            tool_calls=tool_calls,
            model=resp.model_version or model,
            input_tokens=(usage.prompt_token_count or 0) if usage else 0,
            # "Thinking" tokens count against quota too, so include them.
            output_tokens=((usage.candidates_token_count or 0) + thoughts) if usage else 0,
            cached_input_tokens=(usage.cached_content_token_count or 0) if usage else 0,
            reasoning_tokens=thoughts,
            finish_reason=finish_reason,
        )


def _to_gemini_tool(tools: list[dict[str, Any]]) -> genai_types.Tool:
    declarations = [
        genai_types.FunctionDeclaration(
            name=t["function"]["name"],
            description=t["function"].get("description", ""),
            parameters_json_schema=t["function"].get("parameters"),
        )
        for t in tools
    ]
    return genai_types.Tool(function_declarations=declarations)
