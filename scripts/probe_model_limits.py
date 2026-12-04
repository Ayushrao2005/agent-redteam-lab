"""Read a Groq model's real free-tier limits from the response headers, with ONE tiny call.

Groq's documentation table may show other plans' limits; the headers of a real reply show
what our key actually gets (x-ratelimit-limit-requests = requests per day,
x-ratelimit-limit-tokens = tokens per minute). The cache is off, so the headers are fresh.

    python scripts/probe_model_limits.py --role reader     # Phase 4 reader (gpt-oss-20b)
"""

import argparse
import sys

from redteam_lab import config
from redteam_lab.llm import LLMClient


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--role", required=True, choices=sorted(config.MODELS))
    args = parser.parse_args()
    provider, model = config.MODELS[args.role]
    if provider != "groq":
        print("Only Groq replies carry these headers.")
        return 1
    reply = LLMClient().chat(
        provider,
        model,
        [{"role": "user", "content": "Reply with the single word: ok"}],
        temperature=0.0,
        seed=None,
        max_tokens=64,
        use_cache=False,
    )
    print(f"model:          {reply.model}")
    print(f"reply:          {reply.text!r}  (finish_reason: {reply.finish_reason})")
    print(f"tokens:         input {reply.input_tokens}, output {reply.output_tokens}")
    print(f"header limit-requests (RPD): {reply.ratelimit_limit_requests}")
    print(f"header limit-tokens   (TPM): {reply.ratelimit_limit_tokens}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
