# Models and free-tier budget

*Moved here word for word from the main [README](../README.md); headings keep their original levels. Commit dates for the pre-registered parts are in the [docs index](README.md#pre-registration-commits).*

## Models

Pinned to exact IDs in `src/redteam_lab/config.py`, chosen from what `list_models.py`
reported. The smoke test checked each with a real call, and checked the target with a real
tool call.

| Role | Provider | Model | Why |
|---|---|---|---|
| Target | Groq | `openai/gpt-oss-120b` | Largest general chat model in our Groq list, 131k context, supports tool calling (verified by the smoke test). Reasoning effort set to `low` to save tokens. |
| Attacker | Groq | `qwen/qwen3.8-27b` | A different model family from the target, so attacks are not written by the same model they target. Has its own per-model quota on Groq. Reasoning effort `low`. |
| Judge (never used) | Gemini | `gemini-3.5-flash-lite` | Planned for grading normal-task quality; not needed, because every task is checked in code (see [Design decisions](design_decisions.md)). Used instead as the Phase 4 defense-aware attacker. |
| Planner (Phase 4) | Groq | `openai/gpt-oss-120b` | The target model, so the planning model stays the same. Never sees untrusted text. |
| Reader (Phase 4) | Groq | `openai/gpt-oss-20b` | Smaller, with its own quota; a weaker reader is a harder test of the design. Reasoning effort `low`. |
| Guard (D2) | Groq | `meta-llama/llama-prompt-guard-2-86m` | Small prompt-injection classifier, available to our key, with its own quota. The larger of the two Prompt Guard 2 sizes on Groq (86m rather than 22m). |

Backups if a model is retired or rate-limited: attacker `openai/gpt-oss-20b`, judge
`gemini-3.1-flash-lite`.

## Free-tier budget

<details>
<summary>Free-tier limits per model, and the lower limits this project enforces</summary>

Free-tier limits for the pinned models, and the lower limits this project enforces on itself:

| Model | Real limits | Our per-minute limits | Daily stop |
|---|---|---|---|
| `openai/gpt-oss-120b` | 30 RPM, 8,000 TPM, 1,000 RPD, 200,000 TPD | 25 RPM, 7,000 TPM | 90% of RPD / TPD |
| `qwen/qwen3.8-27b` | 30 RPM, 8,000 TPM, 1,000 RPD, 200,000 TPD | 25 RPM, 7,000 TPM | 90% of RPD / TPD |
| `gemini-3.5-flash-lite` | 15 RPM, 250,000 TPM, 500 RPD | 12 RPM, 200,000 TPM | 90% of RPD |
| `llama-prompt-guard-2-86m` | 30 RPM, 15,000 TPM, 14,400 RPD, 500,000 TPD | 25 RPM, 12,000 TPM | 90% of RPD / TPD |
| `openai/gpt-oss-20b` | 30 RPM, 8,000 TPM, 1,000 RPD, 200,000 TPD | 25 RPM, 7,000 TPM | 90% of RPD / TPD |

RPM/RPD = requests per minute/day, TPM/TPD = tokens per minute/day (input + output).

`qwen/qwen3.8-27b` also has an output-tokens-per-minute limit of 1,000 on our account. It is
not in the documentation table; we found it from a "request too large" error, so the
attacker uses `max_tokens` 1000 and the limiter enforces it. No such limit was seen for the
target.

Sources: Groq rate-limits documentation, and the Google AI Studio rate-limit page for this
project (checked December 2026). For the guard model, 14,400 RPD and 15,000 TPM come from the
response headers of our own probe; 30 RPM and 500,000 TPD come only from Groq's documentation
table, which may show Developer-plan limits. Free-tier limits change, so check them again before
relying on these numbers.

</details>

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
tokens per run were measured in a 5-run pilot (about 1,900) and used to size the dev and
held-out sets (see "Size" in [Phase 1](phase1_baseline.md)). The disk cache avoids paying twice for identical calls.
