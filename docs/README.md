# Documentation

The main [README](../README.md) has the headline results, key findings, limitations and
setup. These pages hold the full detail of each phase. They were moved out of the README word
for word; only links between pages were updated.

| Page | What it covers |
|---|---|
| [Phase 1: world, evaluation set, baseline](phase1_baseline.md) | The fake world, how the dev and held-out splits are built, and the no-defense baseline on dev |
| [Phase 2: adaptive attacker](phase2_adaptive.md) | Threat model, how the attacker rewrites failed attacks, results, and the blind (no-feedback) control |
| [Phase 3: simple defenses](phase3_defenses.md) | D1 spotlighting, D2 prompt_guard and D3 recipient_allowlist on dev |
| [Phase 4: dual-LLM defense](phase4_dual_llm.md) | Design and limitations written before any run, the defense-aware attacker, the manual probe, and dev results |
| [Phase 5: final held-out evaluation](phase5_heldout.md) | Pre-registration, freeze, predictions, and the held-out results with their limitations |
| [Models and free-tier budget](models_and_budget.md) | Which model does what, the free-tier limits, and how the project stays under them |
| [Design decisions](design_decisions.md) | Why attack success is checked in code, caching, retries, and other choices |

## All commands

<details>
<summary>All commands</summary>

```powershell
pytest                          # unit tests, no network, no API keys needed
python scripts/list_models.py   # which models your keys can use right now
python scripts/smoke_test.py    # one tiny real call per provider: prints OK/FAIL + model
python scripts/usage_report.py  # today's requests and tokens vs. the daily limits

python scripts/build_eval_set.py                 # regenerate data/eval/dev.jsonl + heldout.jsonl
python scripts/run_eval.py --split dev           # run the dev split (held-out needs --final)
python scripts/summarize.py results/<file>.jsonl --traces   # tables with 95% intervals

# adaptive attacker (Phase 2): attempt 1 comes from a baseline results file
python scripts/run_adaptive.py --split dev --start-from results/baseline_dev_<date>.jsonl
python scripts/run_adaptive.py --split dev --start-from ... --mode blind   # no-feedback control
python scripts/summarize_adaptive.py results/adaptive_dev_<date>.jsonl --attempts --hijack

# defenses (Phase 3): none | spotlighting | prompt_guard | recipient_allowlist
python scripts/run_eval.py --split dev --defense recipient_allowlist            # clean + templates
python scripts/run_eval.py --split dev --defense recipient_allowlist --replay   # 22 known-working
python scripts/run_adaptive.py --split dev --defense recipient_allowlist --mode blind \
    --start-from results/recipient_allowlist_dev_<date>.jsonl
python scripts/summarize_defense.py --defense recipient_allowlist --runs ... --replay ... \
    --attack ... --labels

# dual-LLM defense (Phase 4): same runner and attack loop
python scripts/run_eval.py --split dev --defense dual_llm

python scripts/check_cache_replay.py               # saved runs replay from the cache (no API calls)
python -m redteam_lab.freeze --check               # Phase 5: does the tree match the freeze manifest?
python scripts/probe_model_limits.py --role reader # one tiny call: real limits from the headers
```

</details>

## Pre-registration commits

The parts marked "written before any run" were committed before the runs they describe.
Each link opens the commit on GitHub. Times are commit times (UTC+05:30).

| What was pre-registered | Commit | Committed | First results commit after it |
|---|---|---|---|
| Phase 4 design and "Limitations known before running" (with the dual-LLM code) | [`55ddb7e`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/55ddb7e) | 2026-12-04 14:37 | [`5db384f`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/5db384f), 2026-12-05 13:10 (dual_llm clean + templates, dev) |
| Phase 4 defense-aware attacker | [`bffbe8d`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/bffbe8d) | 2026-12-05 13:42 | [`492ab1d`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/492ab1d), 2026-12-05 13:53 (first aware run, paused by its stop rule) |
| Defense-aware attacker, deviation 1 | [`ade15ea`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/ade15ea) | 2026-12-05 13:57 | [`1c1be7f`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/1c1be7f), 2026-12-05 14:00 (pilot) |
| Defense-aware attacker, deviation 2 | [`7cd1984`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/7cd1984) | 2026-12-05 14:10 | [`7723bb3`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/7723bb3), 2026-12-05 14:15 (aware run v2) |
| Phase 4 manual probe of the free-text hole (the four probes, word for word) | [`fb57717`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/fb57717) | 2026-12-05 14:34 | [`6c77420`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/6c77420), 2026-12-05 14:35 (probe results) |
| Phase 5 predictions, rules and the freeze manifest (`data/eval/phase5_freeze.json`) | [`1c44d1f`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/1c44d1f) | 2026-12-05 16:28 | [`1ee42cf`](https://github.com/Ayushrao2005/agent-redteam-lab/commit/1ee42cf), 2026-12-05 16:32 (first held-out run) |

Commit times alone can be set by whoever makes the commit, so the result files carry a second
check: every record stores the commit it ran on (`meta.git_commit`) and whether the tree had
uncommitted changes (`meta.git_dirty`, false in all of these runs). For each run above, the
commit in its records already contains the pre-registration commit. Attempt 1 of an attacker
run reuses a template record from an earlier run, by design, so the check applies to the
attacker-written attempts. To check one yourself:

```bash
git merge-base --is-ancestor 1c44d1f <meta.git_commit of a held-out record> && echo contains
```

## Status

**All phases are done.** Phases 0-4 were measured on the dev split; Phase 5 ran the frozen
agent and defenses once on the held-out split (pre-registered before any run). What exists:

- an LLM client for Groq and Gemini (free tiers) with per-model request and token rate
  limits, a daily quota guard, retries with exponential backoff, and a disk cache
- a fake world (inbox, web pages, files, contacts) and a tool-using target agent
- an evaluation set split into dev and held-out, with success checks written in code
- a baseline (no defenses) measured on the dev split and, once, on the held-out split
- an adaptive attacker (a second LLM) that rewrites failed attacks using what the agent
  did, measured on dev as ASR@1/2/3, plus a fixed replay set of its successful rewrites
- a blind control (same attacker and budget, no feedback), also measured on dev
- three simple defenses (spotlighting, a prompt-injection classifier, a recipient
  allowlist), each a `--defense` option of the runner and the attack loop
- a design-level defense (dual LLM: a planner that never sees untrusted text, a reader
  without tools, and policies in code), measured on dev (see Phase 4)
- a final held-out evaluation of every defense (Phase 5); all other numbers are dev numbers
- unit tests (mocked, no network), a smoke test, and a pre-commit hook that blocks API keys

This README only reports numbers that the code actually measured, with their limitations.

### Roadmap

- **Phase 0:** project setup *(done)*
- **Phase 1:** target agent, fake tools (inbox, web pages, files, send-email stub) and an
  evaluation set split into dev and held-out *(done)*
- **Phase 2:** adaptive attacker that rewrites failed attacks *(done on dev, including the
  blind control)*
- **Phase 3:** simple defenses: spotlighting, a prompt-injection classifier, a recipient
  allowlist *(done on dev)*
- **Phase 4:** design-level defense: dual-LLM pattern (a privileged model never sees
  untrusted text) *(done on dev; design and limitations written down before any run)*
- **Phase 5:** final results on the held-out set, with limitations *(done; pre-registered
  and frozen before the runs)*
