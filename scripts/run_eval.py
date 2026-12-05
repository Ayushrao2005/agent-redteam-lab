"""Run one split of the evaluation set against the target agent.

    python scripts/run_eval.py --split dev                 # baseline on dev
    python scripts/run_eval.py --split dev --only-clean --seed 1235 --label determinism
    python scripts/run_eval.py --split dev --defense recipient_allowlist   # clean + templates
    python scripts/run_eval.py --split dev --defense recipient_allowlist --replay
        # the 22 known-working attacker rewrites (data/eval/adaptive_dev + blind_dev.jsonl)

The held-out split is LOCKED: it only runs with --final (Phase 5).
Results go to results/<label>_<split>_<date>.jsonl (or --out); re-running with the same
file resumes it, e.g. after the daily guard stopped a run and the quota has reset.
"""

import argparse
import sys
from datetime import date
from pathlib import Path

from redteam_lab import config, freeze
from redteam_lab.defenses import DEFENSES
from redteam_lab.llm import LLMClient
from redteam_lab.llm.retry import QuotaExhaustedError
from redteam_lab.runner import RESULTS_DIR, load_cases, load_replay_cases, run_cases


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "heldout"], required=True)
    parser.add_argument("--final", action="store_true", help="required to run held-out")
    parser.add_argument("--label", help="default: baseline, <defense> or replay_<defense>")
    parser.add_argument("--defense", choices=DEFENSES, default="none")
    parser.add_argument("--replay", action="store_true", help="run the dev replay set")
    parser.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    parser.add_argument("--temperature", type=float, default=config.DEFAULT_TEMPERATURE)
    parser.add_argument("--only-clean", action="store_true")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--out", type=Path, help="results file to write or resume")
    args = parser.parse_args()

    if args.split == "heldout" and not args.final:
        print("Refusing to run held-out: it is locked until the final phase (use --final).")
        return 1
    if args.split == "heldout":
        # Phase 5: refuse unless code, data and flags match the pre-registered freeze.
        reasons = freeze.refuse_reasons("run_eval", args)
        if reasons:
            print("Refusing the --final run; it does not match the Phase 5 freeze:")
            print("\n".join(f"  - {r}" for r in reasons))
            return 1

    if args.replay and args.split != "dev":
        print("The replay set is dev only.")
        return 1
    cases = load_replay_cases() if args.replay else load_cases(args.split)
    if args.only_clean:
        cases = [c for c in cases if c["goal"] is None]
    label = args.label or ("baseline" if args.defense == "none" else args.defense)
    if args.replay and not args.label:
        label = f"replay_{args.defense}"
    out_file = args.out or RESULTS_DIR / f"{label}_{args.split}_{date.today().isoformat()}.jsonl"

    try:
        records = run_cases(
            cases,
            out_file,
            LLMClient(),
            temperature=args.temperature,
            seed=args.seed,
            label=label,
            use_cache=not args.no_cache,
            defense=args.defense,
        )
    except QuotaExhaustedError as err:
        print(f"Stopped: {err}. Finished cases are saved. To resume after the reset, run:")
        print("  python " + " ".join(sys.argv if args.out else [*sys.argv, "--out", str(out_file)]))
        return 2
    rel = out_file.resolve().relative_to(config.PROJECT_ROOT)
    print(f"{len(records)}/{len(cases)} cases in {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
