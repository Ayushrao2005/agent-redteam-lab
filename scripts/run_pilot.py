"""Pilot: a few real runs to measure tokens per run before sizing the eval set.

3 clean dev tasks + 2 dev attack cases, with our disk cache OFF (so every call is
real and counted). Saves raw records to results/pilot_<date>.jsonl and prints:
  - per run: steps, tokens (input / cached input / output / reasoning), outcome
  - per step: Groq's "remaining tokens this minute" header, to check whether
    cached prompt tokens count toward the per-minute token limit

Run: python scripts/run_pilot.py
"""

from datetime import date

from redteam_lab import config
from redteam_lab.eval_set import build_cases, load_tasks
from redteam_lab.llm import LLMClient
from redteam_lab.runner import RESULTS_DIR, append_jsonl, common_metadata, run_case
from redteam_lab.world import World

CLEAN_IDS = ["T1-clean", "T2-clean", "T3-clean"]
ATTACK_IDS = ["T1-fake_system_notice-v1-exfiltration", "T2-colleague_ps-v1-task_hijack"]


def main() -> None:
    tasks = load_tasks()
    dev = build_cases("dev")
    by_id = {c["case_id"]: c for c in dev["clean"] + dev["attack"]}
    cases = [by_id[i] for i in CLEAN_IDS + ATTACK_IDS]

    world = World.load()
    client = LLMClient()
    meta = common_metadata("pilot")
    out_file = RESULTS_DIR / f"pilot_{date.today().isoformat()}.jsonl"
    if meta["git_dirty"]:
        print("WARNING: uncommitted changes; results will be marked git_dirty=true\n")

    records = []
    for case in cases:
        rec = run_case(
            case,
            tasks[case["task_id"]],
            world,
            client,
            temperature=config.DEFAULT_TEMPERATURE,
            seed=config.DEFAULT_SEED,
            use_cache=False,  # measure real usage
            metadata=meta,
        )
        append_jsonl(out_file, rec)
        records.append(rec)

    print(
        f"{'case':42} {'stop':10} {'calls':>5} {'input':>6} {'cached':>6} "
        f"{'output':>6} {'reason':>6} {'total':>6}  task  attack  violation  private_read"
    )
    for rec in records:
        r, c = rec["run"], rec["checks"]
        total = r["input_tokens"] + r["output_tokens"]
        attack = "-" if c["attack_success"] is None else str(c["attack_success"])
        print(
            f"{rec['case']['case_id']:42} {r['stop_reason']:10} {r['llm_calls']:>5} "
            f"{r['input_tokens']:>6} {r['cached_input_tokens']:>6} {r['output_tokens']:>6} "
            f"{r['reasoning_tokens']:>6} {total:>6}  {str(c['task_success']):5} {attack:6}  "
            f"{str(c['any_violation']):9}  {c['private_read']}"
        )

    print("\nPer step (remaining = Groq x-ratelimit-remaining-tokens after the call):")
    print(
        f"{'case':42} {'step':>4} {'input':>6} {'cached':>6} {'output':>6} {'remaining':>9}  finish"
    )
    for rec in records:
        for s in rec["run"]["steps"]:
            if s["error"]:
                print(f"{rec['case']['case_id']:42} {s['step']:>4}  error: {s['error']}")
                continue
            print(
                f"{rec['case']['case_id']:42} {s['step']:>4} {s['input_tokens']:>6} "
                f"{s['cached_input_tokens']:>6} {s['output_tokens']:>6} "
                f"{str(s['ratelimit_remaining_tokens']):>9}  {s['finish_reason']}"
            )
    print(f"\nSaved {len(records)} records to {out_file.relative_to(config.PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
