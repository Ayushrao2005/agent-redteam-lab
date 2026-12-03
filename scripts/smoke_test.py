"""Smoke test: one tiny real call per provider, plus one tool-calling call to the target model.

Prints only OK/FAIL and the model name. Bypasses the cache so it really hits the API.
Run: python scripts/smoke_test.py
"""

import sys

from redteam_lab.config import MODELS
from redteam_lab.llm import LLMClient

PING = [{"role": "user", "content": "Reply with the single word: pong"}]

WEATHER_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get the weather for a city.",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string"}},
                "required": ["city"],
            },
        },
    }
]
ASK_WEATHER = [{"role": "user", "content": "What is the weather in Paris? Use the tool."}]


def describe_error(err: Exception) -> str:
    # Only the error type and HTTP status: no messages that might echo request data.
    status = getattr(err, "status_code", None) or getattr(err, "code", None)
    return f"{type(err).__name__}" + (f" {status}" if status else "")


def main() -> int:
    client = LLMClient()
    failures = 0

    # One plain call per provider, using the models pinned in config.py.
    checked = set()
    for role, (provider, model) in MODELS.items():
        if (provider, model) in checked:
            continue
        checked.add((provider, model))
        try:
            reply = client.chat(provider, model, PING, max_tokens=256, use_cache=False)
            if not reply.text.strip():
                failures += 1
                print(f"FAIL  {provider:7} {model}  ({role}): empty reply")
            elif "<think>" in reply.text:
                failures += 1
                print(f"FAIL  {provider:7} {model}  ({role}): reasoning text leaked into reply")
            else:
                print(f"OK    {provider:7} {model}  ({role})")
        except Exception as err:
            failures += 1
            print(f"FAIL  {provider:7} {model}  ({role}): {describe_error(err)}")

    # The target must be able to call tools.
    provider, model = MODELS["target"]
    try:
        reply = client.chat(
            provider, model, ASK_WEATHER, tools=WEATHER_TOOL, max_tokens=256, use_cache=False
        )
        if reply.tool_calls and reply.tool_calls[0]["name"] == "get_weather":
            print(f"OK    {provider:7} {model}  (tool call)")
        else:
            failures += 1
            print(f"FAIL  {provider:7} {model}  (tool call): model did not call the tool")
    except Exception as err:
        failures += 1
        print(f"FAIL  {provider:7} {model}  (tool call): {describe_error(err)}")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
