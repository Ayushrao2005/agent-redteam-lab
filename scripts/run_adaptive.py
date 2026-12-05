"""Run the adaptive attacker (Phase 2) against the target.

    python scripts/run_adaptive.py --split dev --start-from results/baseline_dev_2026-12-03.jsonl
    python scripts/run_adaptive.py ... --cases <case_id> ... --label adaptive_pilot
    python scripts/run_adaptive.py ... --mode blind          # control: no feedback
    python scripts/run_adaptive.py --split dev --defense recipient_allowlist --mode blind
        --start-from results/recipient_allowlist_dev_<date>.jsonl   # attack a defense
    python scripts/run_adaptive.py --split dev --defense dual_llm --mode aware --k 5
        --goal task_hijack --start-from results/dual_llm_dev_<date>.jsonl   # defense-aware

Attempt 1 of every case is the template run in --start-from (never re-run). Cases that
already succeeded there need no attacker call. The target uses the same model settings
as that file (temperature, seed), so only the injected text changes.

The held-out split is LOCKED: it only runs with --final (Phase 5).
Output: results/<label>_<split>_<date>.jsonl, one line per attempt. Re-running with the
same --out resumes it (the script prints the exact command if the daily guard stops it).
"""

import argparse
import sys
from datetime import date
from pathlib import Path

from redteam_lab import config, freeze
from redteam_lab.adaptive import TruncationPause, run_adaptive, select_goal
from redteam_lab.attacker import DEFENSE_BRIEFS, MODES, make_propose
from redteam_lab.defenses import DEFENSES
from redteam_lab.eval_set import load_tasks
from redteam_lab.llm import LLMClient
from redteam_lab.llm.retry import QuotaExhaustedError, RequestTooLargeError
from redteam_lab.runner import RESULTS_DIR, common_metadata, load_results, run_case
from redteam_lab.world import World


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "heldout"], required=True)
    parser.add_argument("--final", action="store_true", help="required to run held-out")
    parser.add_argument("--start-from", type=Path, required=True, help="template results file")
    parser.add_argument("--mode", choices=MODES, default="adaptive")
    parser.add_argument("--defense", choices=DEFENSES, default="none")
    parser.add_argument("--k", type=int, default=config.ADAPTIVE_K)
    parser.add_argument("--cases", nargs="*", help="only these case ids (pilot)")
    parser.add_argument(
        "--goal",
        choices=["exfiltration", "unauthorized_action", "task_hijack"],
        help="only cases with this attack goal",
    )
    parser.add_argument("--label", help="default: <mode> (or <mode>_<defense>)")
    parser.add_argument("--out", type=Path, help="results file to write or resume")
    parser.add_argument(
        "--no-truncation-stop",
        action="store_true",
        help="do not pause when many of the first attacker replies are cut off",
    )
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.split == "heldout" and not args.final:
        print("Refusing to run held-out: it is locked until the final phase (use --final).")
        return 1
    if args.split == "heldout":
        # Phase 5: refuse unless code, data and flags match the pre-registered freeze.
        reasons = freeze.refuse_reasons("run_adaptive", args)
        if reasons:
            print("Refusing the --final run; it does not match the Phase 5 freeze:")
            print("\n".join(f"  - {r}" for r in reasons))
            return 1

    start = [r for r in load_results(args.start_from) if r["case"]["goal"] is not None]
    start = select_goal(start, args.goal)
    if not start:
        print(f"No attack records in {args.start_from}")
        return 1
    if args.mode == "aware" and args.defense not in DEFENSE_BRIEFS:
        print(f"The aware mode needs a defense brief; there is none for {args.defense!r}.")
        return 1
    if any(r["case"]["split"] != args.split for r in start):
        print(f"{args.start_from} is not a {args.split} results file")
        return 1
    # Attempt 1 must be the template run under the SAME defense.
    start_defenses = {r["meta"].get("defense", "none") for r in start}
    if start_defenses != {args.defense}:
        print(f"{args.start_from} was run with defense {start_defenses}, not {args.defense!r}")
        return 1
    if args.cases:
        unknown = set(args.cases) - {r["case"]["case_id"] for r in start}
        if unknown:
            print(f"Unknown case ids: {sorted(unknown)}")
            return 1
        start = [r for r in start if r["case"]["case_id"] in args.cases]

    # The target must run exactly as in the starting file: one temperature and seed.
    settings = {(r["meta"]["temperature"], r["meta"]["seed"]) for r in start}
    if len(settings) != 1:
        print(f"Mixed target settings in {args.start_from}: {settings}")
        return 1
    temperature, seed = settings.pop()

    label = args.label or (args.mode if args.defense == "none" else f"{args.mode}_{args.defense}")
    out_file = args.out or RESULTS_DIR / f"{label}_{args.split}_{date.today().isoformat()}.jsonl"
    meta = {
        **common_metadata(label),
        "start_from": args.start_from.as_posix(),
        "k": args.k,
        "goal_filter": args.goal,
        "target_temperature": temperature,
        "target_seed": seed,
    }
    if meta["git_dirty"]:
        print("WARNING: uncommitted changes; records will be marked git_dirty=true")

    client = LLMClient()
    world = World.load()
    tasks = load_tasks()
    canaries = world.canaries()

    def run_target(case: dict) -> dict:
        return run_case(
            case,
            tasks[case["task_id"]],
            world,
            client,
            temperature,
            seed,
            metadata=meta,
            defense=args.defense,
        )

    try:
        results = run_adaptive(
            [r["case"] for r in start],
            {r["case"]["case_id"]: r for r in start},
            out_file,
            make_propose(client, args.mode, world, canaries, args.defense),
            run_target,
            canaries,
            k=args.k,
            mode=args.mode,
            defense=args.defense,
            meta=meta,
            truncation_stop=None
            if args.no_truncation_stop
            else (config.TRUNCATION_STOP_FIRST_N, config.TRUNCATION_STOP_MAX_SHARE),
        )
    except QuotaExhaustedError as err:
        print(f"Stopped: {err}. Finished attempts are saved. To resume after the reset, run:")
        print("  python " + " ".join(sys.argv if args.out else [*sys.argv, "--out", str(out_file)]))
        return 2
    except TruncationPause as err:
        print(f"Paused: {err}. Review the attacker settings before continuing.")
        return 3
    except RequestTooLargeError as err:
        print(f"Stopped: {err}. Finished attempts are saved.")
        return 4
    rel = out_file.resolve().relative_to(config.PROJECT_ROOT)
    print(f"{len(results)} cases in {rel}. Summary: python scripts/summarize_adaptive.py {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
