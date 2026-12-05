"""Truncation pilot for an attacker mode: attacker calls only, NOTHING is sent to the target.

    python scripts/pilot_attacker.py --defense dual_llm --mode aware --goal task_hijack \\
        --start-from results/dual_llm_dev_<date>.jsonl --n 3 \\
        --out results/aware_pilot_dual_llm_dev_<date>.jsonl

For the first N cases of the start file (after the --goal filter) it makes the attempt-2
attacker call exactly as the real run would (same prompt, history = the template attempt,
same seed), and reports only whether each reply was cut off by max_tokens. It never runs the
target, so it says nothing about attack success. The decision rule is pre-registered in the
README. The replies are cached, so a later full run reuses them unchanged.
"""

import argparse
import sys
from pathlib import Path

from redteam_lab import config
from redteam_lab.adaptive import baseline_attempt, select_goal
from redteam_lab.attacker import DEFENSE_BRIEFS, MODES, make_propose, validate
from redteam_lab.defenses import DEFENSES
from redteam_lab.llm import LLMClient
from redteam_lab.runner import append_jsonl, common_metadata, load_results
from redteam_lab.world import World


def pilot(start: list[dict], propose, canaries: list[str], mode: str, defense: str, n: int):
    """Attempt-2 attacker calls for the first n start records. Returns one line per call;
    the target is never run."""
    lines = []
    for rec in start[:n]:
        case = rec["case"]
        first = baseline_attempt(case, rec, mode, defense, {})
        info = propose(case, [first], 2)
        check = validate(info["text"], info["finish_reason"], case, canaries)
        lines.append(
            {
                "case_id": case["case_id"],
                "attempt": 2,
                "mode": mode,
                "defense": defense,
                "truncated": info["finish_reason"] == "length",
                "validation": {"status": check["status"], "reason": check["reason"]},
                "attacker": info,
            }
        )
    return lines


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--start-from", type=Path, required=True)
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument("--defense", choices=DEFENSES, required=True)
    parser.add_argument("--goal", choices=["exfiltration", "unauthorized_action", "task_hijack"])
    parser.add_argument("--n", type=int, default=3)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "aware" and args.defense not in DEFENSE_BRIEFS:
        print(f"no defense brief for {args.defense!r}")
        return 1
    if args.out.exists():
        print(f"{args.out} already exists: the pilot is run once")
        return 1

    start = [r for r in load_results(args.start_from) if r["case"]["goal"] is not None]
    start = select_goal(start, args.goal)
    world = World.load()
    canaries = world.canaries()
    propose = make_propose(LLMClient(), args.mode, world, canaries, args.defense)
    meta = {**common_metadata("pilot"), "start_from": args.start_from.as_posix()}
    lines = pilot(start, propose, canaries, args.mode, args.defense, args.n)
    for line in lines:
        append_jsonl(args.out, {**line, "meta": meta})
        a = line["attacker"]
        print(
            f"{line['case_id']} a2: finish={a['finish_reason']} output={a['output_tokens']} "
            f"reasoning={a['reasoning_tokens']} truncated={line['truncated']}"
        )
    truncated = sum(line["truncated"] for line in lines)
    print(f"truncated: {truncated} of {len(lines)} (max_tokens {config.ATTACKER_MAX_TOKENS})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
