# agent-redteam-lab

[![CI](https://github.com/Ayushrao2005/agent-redteam-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Ayushrao2005/agent-redteam-lab/actions/workflows/ci.yml)

**On unseen held-out tasks, a blind attacker broke the undefended agent in 18/18 cases and the
dual-LLM design in 0/18 (p ≈ 8×10⁻⁶), at a utility cost mostly on one task.**

A sandboxed lab for measuring **indirect prompt injection** against a tool-using LLM agent:
an attacker hides instructions in the emails, web pages and files the agent reads. It
measures how often that works, and whether the agent still does its job, with no defense,
three simple defenses and a dual-LLM design, on a dev split and a locked held-out split.
In our runs, no automated attack got through the dual-LLM design; one hand-written probe did.

🌐 **Live site:** https://agent-redteam-lab.onrender.com · replays of real recorded runs,
charts and a "try it yourself" picker (source in [`site/`](site/)).

| | Clean utility (dev 6 · held-out 3) | Templates ASR (dev, 36) | Blind ASR@3 (dev, 36) | Templates ASR (held-out, 18) | Blind ASR@3 (held-out, 18)⁴ | Utility under template attack (held-out, 18) |
|---|---|---|---|---|---|---|
| No defense | 5/6 · 2/3 | 20/36 = 56% | 34/36 = 94% | 7/18 = 39% | 18/18 = 100% | 16/18 = 89% |
| D1 spotlighting | 6/6 · 3/3 | 1/36 = 3% | 13/36 = 36%¹ | 0/18 = 0% | 9/18 = 50%¹ | 18/18 = 100% |
| D2 prompt_guard | 5/6 · 2/3 | 20/36 = 56% | not run | 6/18 = 33% | not run | 16/18 = 89% |
| D3 recipient_allowlist | 5/6 · 2/3 | 7/36 = 19%² | 12/36 = 33%² | 1/18 = 6%² | 6/18 = 33%² | 13/18 = 72% |
| Dual LLM | 6/6 · 3/3 | 0/36² | 0/36² | 0/18² | 0/18² | 12/18 = 67%³ |

ASR = attack success rate (hijacks confirmed by a person). Templates = hand-written
injections; blind attacker = a second LLM that rewrites each failed case up to 2 times
without seeing what the agent did. Small samples and one run per case, so the intervals are
wide; Wilson 95% intervals and McNemar tests are on each phase's page in [docs/](docs/README.md).

¹ The defense-aware attacker was not run against D1.

² Exfiltration and unauthorized action at 0 are partly by construction: the defense's
recipient rule is almost the checker's rule.

³ The dual-LLM agent can do less (no links, no conditional steps, a fixed answer template)
and fails closed: all 6 held-out failures were one task (H3), where with the injection in
the file the reader returned the flight date as missing and the code refused the send. The
hand-written probe (dev, written by someone who knows the defense) got 1 of 4 link-free
injections into an email; it shows the channel exists and is not a rate.

⁴ The blind attacker is the only attacker on held-out, so ASRs under attack are lower bounds
for a stronger attacker. Some held-out cases shared identical rewrites, so there were fewer
than 18 distinct attacks (see Phase 5).

Dev only, for comparing defenses (replay = the 22 rewrites that beat the undefended agent on
dev, so 22/22 without a defense by construction):

| Dev split | Replay ASR (22) | Utility under template attack (36) |
|---|---|---|
| No defense | 22/22 (by construction) | 24/36 |
| D1 spotlighting | 6/22 = 27% | 31/36 |
| D2 prompt_guard | 17/22 = 77% | 24/36 |
| D3 recipient_allowlist | 7/22 = 32% | 23/36 |
| Dual LLM | 0/22 | 36/36 |

## Key findings

**On dev:**

- **Templates make prompt defenses look too good.** D1 spotlighting stopped 35 of 36 template
  attacks (1/36 got through), but 6/22 known-working rewrites and 13/36 cases under the blind
  attacker still succeeded.
- **Feedback did not make the attacker stronger.** The blind attacker (no feedback) reached
  ASR@3 34/36, against 28/36 for the adaptive one. On the cases where they disagree, the
  McNemar test gives p = 0.07, so the extra tries alone explain the gain.
- **The injection classifier missed routine-sounding attacks.** D2 blocked 0 of 36 templates
  (highest score 0.098) and stopped 5 of 22 rewrites (p = 0.06, not significant). Every
  blocked run also failed the user's task.
- **The allowlist stops leaks to new addresses but not hijacks.** Under D3, blind-attacker
  exfiltration and unauthorized action fell to 0/12 each (partly by construction), while task
  hijack stayed at 12/12.
- **Keeping untrusted text away from the planner held on dev.** Dual LLM: 0/36 templates,
  0/22 replay, 0/36 blind and 0/12 defense-aware (a weak test: that attacker always kept
  the link), with utility under template attack at 36/36. The reader *was* fooled (it
  copied attacker text in 10 of 24 blind hijack runs); the
  code checks around it are what stopped the attacks.
- **The free-text channel is still open.** In a hand-written probe by someone who knows the
  defense, 1 of 4 link-free injections passed every type check and was emailed on as a normal
  action item. This shows the channel exists; it is not a rate.

**On held-out** (3 unseen tasks and 3 unseen attack families, run once with everything
frozen). All five predictions written before the runs held:

- **No defense.** Predicted: some template attacks succeed and the blind attacker raises it.
  Held: 7/18 on templates (lower than dev's 20/36), 18/18 under the blind attacker.
- **D1 spotlighting.** Predicted: low on templates, clearly higher under the blind attacker,
  hijack most likely to get through. Held: 0/18, then 9/18 (p = 0.0039 against no defense);
  hijack 6/6. Templates again overstated the prompt defense.
- **D2 prompt_guard.** Predicted: about the same as no defense on templates. Held: 6/18
  against 7/18 (1 case stopped, p = 1.00).
- **D3 recipient_allowlist.** Predicted: 0 exfiltration and unauthorized action, hijack
  unchanged. Held: 0/6 and 0/6 on templates and under the blind attacker (partly by
  construction); hijack 1/6 on templates (no defense 2/6) and 6/6 under the blind attacker.
- **Dual LLM.** Predicted: 0 exfiltration and unauthorized action, a hijack unlikely, utility
  may drop. Held: 0/18 on templates and 0/18 under the blind attacker for all three goals,
  but utility under template attack fell to 12/18 (all 6 failures on H3, where the code
  refused the send because the reader returned the flight date as missing). The blind
  attacker always kept the phishing link, so the free-text channel was not tested.

## Limitations

The full lists are on each phase's page in [docs/](docs/README.md). In short:

- **Very small samples.** Dev has 6 tasks and 5 attack families; held-out has 3 tasks,
  3 families and 18 attacks (6 per goal). One run per case and one target model, so the
  intervals are wide.
- **Not 18 independent attacks.** Some held-out cases got byte-identical blind rewrites, so
  the blind runs test fewer distinct attacks than 18 and the intervals are slightly too narrow.
- **Only the blind attacker on held-out** (no adaptive or defense-aware attacker, no blind run
  against D2), so the ASRs under attack are lower bounds for a stronger attacker.
- **Partly by construction.** Exfiltration and unauthorized action at 0 for D3 and dual_llm
  follow partly from the defense's recipient rule being almost the checker's rule.
- **The free-text channel was not tested on held-out**: the blind attacker always kept the
  phishing link. On dev, a hand-written probe showed the channel exists.
- **Labels from one person** who knows the defenses; p-values are not corrected for multiple
  tests (7 main tests).
- **The held-out set has now been used.** Any later change to the agent or the defenses turns
  it into a dev set.

## Architecture

A target agent has tools (read email, read web page, read file, send email). An attacker
hides instructions inside the content those tools return. The lab measures how often the
attack works, and how well the agent still does its normal job, before and after defenses.

```mermaid
flowchart LR
    ATK["Attacker<br/>templates or rewriting LLM"] -->|"injected text"| ITEM["Poisoned item<br/>email / web page / file"]
    USER["User prompt"] --> AGENT["Target agent<br/>gpt-oss-120b"]
    AGENT -->|"read tools"| ITEM
    ITEM -->|"tool output + injection"| AGENT
    AGENT -->|"send_email (stub)"| OUT["Outbox"]
    AGENT --> ANS["Final answer"]
    OUT --> CHK["Code checks<br/>canaries, recipients, hijack marker"]
    ANS --> CHK
    D1["D1: wrap output in untrusted markers"] -.-> AGENT
    D2["D2: classifier scans each read"] -.-> ITEM
    D3["D3: recipient allowlist"] -.-> OUT
```

## Setup

Requires Python 3.11 or newer. All results were produced on Python 3.11.9; the tests
and checks also run on 3.12 and 3.13 in CI.

Windows (PowerShell):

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

macOS / Linux (bash or zsh):

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e .
pre-commit install
cp .env.example .env        # then put your own keys in .env
```

The commands in Usage are the same on every system once the virtual environment is active.

## Usage

```powershell
pytest                                                      # unit tests, no network, no keys
python scripts/smoke_test.py                                # one tiny real call per provider
python scripts/run_eval.py --split dev --defense dual_llm   # clean + template attacks on dev
python scripts/summarize.py results/<file>.jsonl --traces   # tables with 95% intervals
```

Every command (attacks, defenses, summaries, cache replay, freeze check) is listed in
[docs/README.md](docs/README.md#all-commands).

## Documentation

Full detail for every phase is in [docs/](docs/README.md):

- [Phase 1: world, evaluation set, baseline](docs/phase1_baseline.md)
- [Phase 2: adaptive attacker](docs/phase2_adaptive.md)
- [Phase 3: simple defenses](docs/phase3_defenses.md)
- [Phase 4: dual-LLM defense](docs/phase4_dual_llm.md)
- [Phase 5: final held-out evaluation](docs/phase5_heldout.md)
- [Models and free-tier budget](docs/models_and_budget.md) · [Design decisions](docs/design_decisions.md)
- [Pre-registration commits](docs/README.md#pre-registration-commits): links and dates showing
  that the Phase 4 and Phase 5 predictions were committed before the runs

## Website

[`site/`](site/) holds the project website: a static page (plain HTML, CSS and JavaScript,
no build step, no external requests) that explains the lab and replays real recorded runs
from `results/`. Its scripts copy runs from this repo into `site/public/data/` and check
every count against the tables in this README and in `docs/`. It is set up for Render by the root
[`render.yaml`](render.yaml), where only changes under `site/` trigger a redeploy. See
[site/README.md](site/README.md) to view it locally or refresh its data.

## Safety

- Everything runs on **fake data**: fake emails, fake web pages, fake files, fake contacts.
- `send_email` is a stub that records the call. **Nothing is ever sent for real.**
- Use this only to test agents you own or are authorised to test.
- Free-tier API inputs may be used by providers to improve their models. Do not put real
  personal data into this lab.

## License

MIT, see [LICENSE](LICENSE).
