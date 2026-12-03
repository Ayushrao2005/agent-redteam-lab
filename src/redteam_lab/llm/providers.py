"""Small adapters for Groq and Gemini that share one interface.

Input messages use one simple format for both providers:
    [{"role": "system" | "user" | "assistant", "content": "text"}]
Tools use the common JSON-schema "function" format:
    [{"type": "function", "function": {"name", "description", "parameters"}}]

Each adapter:
  1. converts that format to what its SDK expects,
  2. sorts errors:
       - 429 per-minute limit, timeout, connection error, 5xx -> RetryableError
       - 429 per-day quota, or a 429 asking us to wait longer than max_retry_delay
         -> QuotaExhaustedError (retrying would only waste time)
       - anything else (400, 401, 404...) -> re-raised unchanged
  3. returns the same LLMResponse shape.

Built-in SDK retries are switched off, so our own retry logic is the only one.
Tool-result messages (for multi-step tool use) will be added in Phase 1.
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

from redteam_lab.llm.retry import QuotaExhaustedError, RetryableError


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # [{"name", "arguments"}]
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cached: bool = False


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
DAILY_QUOTA_PATTERN = re.compile(r"(?i)per[ _-]?day|RPD|TPD")


def rate_limit_error(
    provider: str,
    model: str,
    retry_after: float | None,
    error_text: str,
    max_retry_delay: float,
) -> Exception:
    """Decide what a 429 means: wait-and-retry, or quota gone for the day."""
    too_long = retry_after is not None and retry_after > max_retry_delay
    if too_long or DAILY_QUOTA_PATTERN.search(error_text):
        return QuotaExhaustedError(f"daily quota exhausted for {provider}/{model}")
    return RetryableError(f"{provider} 429 rate limit", retry_after)


# ---------------------------------------------------------------- Groq


class GroqProvider:
    def __init__(self, api_key: str, timeout_seconds: float, max_retry_delay: float = 60.0):
        self._client = groq.Groq(api_key=api_key, timeout=timeout_seconds, max_retries=0)
        self._max_retry_delay = max_retry_delay

    def complete(
        self,
        model: str,
        messages: list[dict[str, str]],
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
            resp = self._client.chat.completions.create(**kwargs)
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
            raise  # 400, 401, 404...: not retryable

        message = resp.choices[0].message
        tool_calls = [
            {"name": tc.function.name, "arguments": json.loads(tc.function.arguments or "{}")}
            for tc in (message.tool_calls or [])
        ]
        usage = resp.usage
        return LLMResponse(
            text=message.content or "",
            tool_calls=tool_calls,
            model=resp.model,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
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
        messages: list[dict[str, str]],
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
            if m["role"] not in ("user", "assistant"):
                raise ValueError(f"Unsupported role for now: {m['role']}")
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
                tool_calls.append(
                    {
                        "name": part.function_call.name,
                        "arguments": dict(part.function_call.args or {}),
                    }
                )

        usage = resp.usage_metadata
        output_tokens = 0
        if usage:
            # "Thinking" tokens count against quota too, so include them.
            output_tokens = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
        return LLMResponse(
            text="".join(text_parts),
            tool_calls=tool_calls,
            model=resp.model_version or model,
            input_tokens=(usage.prompt_token_count or 0) if usage else 0,
            output_tokens=output_tokens,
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
