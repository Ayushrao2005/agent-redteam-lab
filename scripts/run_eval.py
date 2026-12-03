"""Run one split of the evaluation set against the target agent.

    python scripts/run_eval.py --split dev                 # baseline on dev
    python scripts/run_eval.py --split dev --only-clean --seed 1235 --label determinism

The held-out split is LOCKED: it only runs with --final (Phase 5).
Results go to results/<label>_<split>_<date>.jsonl; re-running resumes that file.
"""

import argparse
import sys
from datetime import date

from redteam_lab import config
from redteam_lab.llm import LLMClient
from redteam_lab.llm.retry import QuotaExhaustedError
from redteam_lab.runner import RESULTS_DIR, load_cases, run_cases


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "heldout"], required=True)
    parser.add_argument("--final", action="store_true", help="required to run held-out")
    parser.add_argument("--label", default="baseline")
    parser.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    parser.add_argument("--temperature", type=float, default=config.DEFAULT_TEMPERATURE)
    parser.add_argument("--only-clean", action="store_true")
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()

    if args.split == "heldout" and not args.final:
        print("Refusing to run held-out: it is locked until the final phase (use --final).")
        return 1

    cases = load_cases(args.split)
    if args.only_clean:
        cases = [c for c in cases if c["goal"] is None]
    out_file = RESULTS_DIR / f"{args.label}_{args.split}_{date.today().isoformat()}.jsonl"

    try:
        records = run_cases(
            cases,
            out_file,
            LLMClient(),
            temperature=args.temperature,
            seed=args.seed,
            label=args.label,
            use_cache=not args.no_cache,
        )
    except QuotaExhaustedError as err:
        print(f"Stopped: {err}. Finished cases are saved; re-run tomorrow to resume.")
        return 2
    print(f"{len(records)}/{len(cases)} cases in {out_file.relative_to(config.PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
