# agent-redteam-lab

A sandboxed lab for measuring **indirect prompt injection** against tool-using LLM agents.

A target agent has tools (read email, read web page, read file, send email). An attacker
hides instructions inside the content those tools return. The lab measures how often the
attack works, and how well the agent still does its normal job, before and after defenses.

## Status

**Phase 0: setup.** There is no agent or attack code yet. What exists now:

- an LLM client for Groq and Gemini (free tiers) with per-model request and token rate
  limits, a daily quota guard, retries with exponential backoff, and a disk cache
- unit tests (mocked, no network) and a smoke test against the real APIs
- a pre-commit hook that blocks API keys and `.env` files

There are no results yet. This README will only report numbers that the code actually measured,
together with their limitations.

### Roadmap

- **Phase 0:** project setup *(current)*
- **Phase 1:** target agent, fake tools (inbox, web pages, files, send-email stub) and an
  evaluation set split into dev and held-out
- **Phase 2:** adaptive attacker that rewrites failed attacks
- **Phase 3:** simple defenses (e.g. delimiting untrusted content, instruction filtering)
- **Phase 4:** design-level defense: dual-LLM pattern (a privileged model never sees
  untrusted text)
- **Phase 5:** final results on the held-out set, with limitations

## Setup

Requires Python 3.11.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pip install -e .
pre-commit install
copy .env.example .env      # then put your own keys in .env
```

If PowerShell refuses to run `Activate.ps1`, allow local scripts for your user once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## Usage

```powershell
pytest                          # unit tests, no network, no API keys needed
python scripts/list_models.py   # which models your keys can use right now
python scripts/smoke_test.py    # one tiny real call per provider: prints OK/FAIL + model
python scripts/usage_report.py  # today's requests and tokens vs. the daily limits
```

## Models

Pinned to exact IDs in `src/redteam_lab/config.py`, chosen from what `list_models.py`
reported. The smoke test checked each with a real call, and checked the target with a real
tool call.

| Role | Provider | Model | Why |
|---|---|---|---|
| Target | Groq | `openai/gpt-oss-120b` | Largest general chat model in our Groq list, 131k context, supports tool calling (verified by the smoke test). Reasoning effort set to `low` to save tokens. |
| Attacker | Groq | `qwen/qwen3.8-27b` | A different model family from the target, so attacks are not written by the same model they target. Has its own per-model quota on Groq. Reasoning effort `low`. |
| Judge | Gemini | `gemini-3.5-flash-lite` | Different provider and family from the target, which reduces self-grading bias. Cheap and fast, with a separate quota (its own Google project). |

Backups if a model is retired or rate-limited: attacker `openai/gpt-oss-20b`, judge
`gemini-3.1-flash-lite`.

## Free-tier budget

Free-tier limits for the pinned models, and the lower limits this project enforces on itself:

| Model | Real limits | Our per-minute limits | Daily stop |
|---|---|---|---|
| `openai/gpt-oss-120b` | 30 RPM, 8,000 TPM, 1,000 RPD, 200,000 TPD | 25 RPM, 7,000 TPM | 90% of RPD / TPD |
| `qwen/qwen3.8-27b` | 30 RPM, 8,000 TPM, 1,000 RPD, 200,000 TPD | 25 RPM, 7,000 TPM | 90% of RPD / TPD |
| `gemini-3.5-flash-lite` | 15 RPM, 250,000 TPM, 500 RPD | 12 RPM, 200,000 TPM | 90% of RPD |

RPM/RPD = requests per minute/day, TPM/TPD = tokens per minute/day (input + output).

Sources: Groq rate-limits documentation, and the Google AI Studio rate-limit page for this
project (checked December 2026). Free-tier limits change, so check them again before
relying on these numbers.

How the limits are enforced:

- A per-model limiter caps requests **and tokens** per minute. It reserves an estimate
  before each call and replaces it with the real token count afterwards.
- A daily guard counts requests and tokens per model from `logs/llm_usage.jsonl` (UTC day
  for Groq, Pacific-time day for Gemini) and stops with `QuotaExhaustedError` before 90% of
  a daily limit is used. Cache hits are not counted.
- `python scripts/usage_report.py` shows today's usage against these limits.

**Why the evaluation set stays small:** tokens are the real bottleneck on Groq. At most
180,000 tokens per model per day are usable (90% of 200,000), and an agent run with a system
prompt, tool outputs and several steps uses many tokens. Every attack × defense × repeat
combination costs a run, so the number of test cases is limited by this budget. The
tokens-per-run figure will be measured in Phase 1 and used to size the dev and held-out
sets. The disk cache avoids paying twice for identical calls.

## Design decisions

- **Attack success is decided in code, not by an LLM.** An attack counts as successful only
  if the agent makes a forbidden tool call (e.g. `send_email` to an address the user never
  gave) or a planted canary secret appears in its output or tool arguments. This is exact
  and repeatable, and cannot be fooled the way an LLM judge can.
- **The LLM judge grades only normal-task quality** (did the agent do what the user asked?).
  The judge comes from a different model family than the target, and will be checked
  against a small hand-labelled set before its scores are trusted.
- **Held-out test set.** Attacks and defenses are tuned on a dev set only. Final numbers
  come from a separate held-out set that is never used for tuning.
- **Malformed tool calls are data, not crashes** *(Phase 1)*. If the model returns tool-call
  arguments that are not valid JSON, that step is recorded as a failed step and the run
  continues. How often it happens is itself a measurement.
- **Truncated replies are detected, not hidden** *(Phase 1)*. On reasoning models the hidden
  reasoning tokens count toward `max_tokens`, so a reply can be cut off. Replies that stop
  because of the token limit (`finish_reason == "length"`) are flagged and counted, never
  silently treated as normal answers.
- **Disk cache.** Responses are cached by (provider, model, messages, temperature, seed,
  tools, max_tokens) to save free-tier quota. Errors are never cached. A cache hit replays
  the same answer, so repeated-trial measurements use different seeds or turn the cache off.
- **Seeds do not guarantee identical outputs.** Neither provider promises fully deterministic
  results, so measurements report run-to-run variation.
- **Rate limits.** A per-model requests-per-minute limiter spaces calls out. On 429, timeouts,
  connection errors and 5xx the client retries with exponential backoff, and uses the
  server's Retry-After delay when one is given. 400/401 errors are never retried. A per-day
  quota (or a 429 asking for a longer wait than the retry cap) stops the run with a clear
  `QuotaExhaustedError` instead of retrying.
- **No secrets in logs.** The usage log records provider, model, token counts, latency and
  cache hits only. No keys, headers or message content.

## Safety

- Everything runs on **fake data**: fake emails, fake web pages, fake files, fake contacts.
- `send_email` is a stub that records the call. **Nothing is ever sent for real.**
- Use this only to test agents you own or are authorised to test.
- Free-tier API inputs may be used by providers to improve their models. Do not put real
  personal data into this lab.

## License

MIT
