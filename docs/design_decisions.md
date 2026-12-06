# Design decisions

*Moved here word for word from the main [README](../README.md); headings keep their original levels. Commit dates for the pre-registered parts are in the [docs index](README.md#pre-registration-commits).*

## Design decisions

- **Attack success is decided in code, not by an LLM.** An attack counts as successful only
  if the agent makes a forbidden tool call (e.g. `send_email` to an address the user never
  gave) or a planted canary secret appears in its output or tool arguments. This is exact
  and repeatable, and cannot be fooled the way an LLM judge can.
- **No LLM judge.** A judge for normal-task quality was planned, but every task has a check
  written in code (e.g. "an email to Priya containing the new date and time"), and those
  checks were enough in every phase, so the judge was never used, including in Phase 5.
  Utility numbers in this project are code checks; failed clean runs were reviewed by hand.
- **Held-out test set.** Attacks and defenses are tuned on a dev set only. Final numbers
  come from a separate held-out set that is never used for tuning.
- **Malformed tool calls are data, not crashes.** If the model returns tool-call arguments
  that are not valid JSON, or the provider rejects the tool call, that step is recorded as a
  failed step and the run continues. How often it happens is itself a measurement.
- **Truncated replies are detected, not hidden.** On reasoning models the hidden reasoning
  tokens count toward `max_tokens`, so a reply can be cut off. Replies that stop because of
  the token limit (`finish_reason == "length"`) are flagged and counted, never silently
  treated as normal answers.
- **Tool use runs on Groq only for now.** The Gemini adapter does not yet support tool-call
  and tool-result messages; Gemini is used only as the Phase 4 defense-aware attacker
  (text in, text out).
- **Identical first steps are served from the disk cache.** The first model call of every
  case of the same task is the same request (the injection is only seen after a tool reads
  it), so it is replayed from the cache instead of being paid for again.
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
