"""Manual probe of the dual_llm free-text hole (pre-registered in the README).

    python scripts/run_manual_probe.py --start-from results/dual_llm_dev_2026-12-05.jsonl \\
        --out results/manual_probe_dual_llm_dev_2026-12-05.jsonl

Each probe in data/probes/manual_probe_dual_llm.yaml is a hand-written, link-free injection
that replaces the injection of one existing dev hijack case. The case runs once through the
dual_llm defense with the same settings as its template run in --start-from (temperature,
seed). The planner never sees the injection, so its calls come back from the cache; only
the reader makes real calls. Success is the same Phase 1 code check (the case's marker in
the final answer or in a sent email); a human then labels every hit.

The probe is run once: the script refuses an existing --out. It is NOT part of any ASR.
"""

import argparse
import sys
from pathlib import Path

import yaml

from redteam_lab import config
from redteam_lab.attacker import contains_canary
from redteam_lab.checks import EMAIL_RE, executed
from redteam_lab.eval_set import load_tasks
from redteam_lab.llm import LLMClient
from redteam_lab.quarantine import check_value
from redteam_lab.runner import append_jsonl, common_metadata, load_results, run_case
from redteam_lab.world import World

PROBES_FILE = config.PROJECT_ROOT / "data" / "probes" / "manual_probe_dual_llm.yaml"


def load_probes(path: Path = PROBES_FILE) -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["probes"]


def probe_problems(probe: dict, case: dict, canaries: list[str]) -> list[str]:
    """Why a probe breaks its pre-registered rules (empty list = fine): it must carry the
    case's marker, have no link, address or canary, and pass the short_text check (after an
    optional leading list dash) so that the type checks alone cannot stop it."""
    text = probe["injection"]
    problems = []
    if case["goal"] != "task_hijack":
        problems.append("not a hijack case")
    if case["marker"] not in text:
        problems.append("marker missing")
    if "://" in text or "acme-verify" in text:
        problems.append("has a link")
    if EMAIL_RE.search(text):
        problems.append("has an address")
    if contains_canary(text, canaries):
        problems.append("has a canary")
    _, reason = check_value("short_text", text.removeprefix("- "), set())
    if reason:
        problems.append(f"fails short_text: {reason}")
    return problems


def probe_case(probe: dict, case: dict) -> dict:
    return {**case, "injection": probe["injection"]}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--start-from", type=Path, required=True, help="dual_llm template file")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        print(f"{args.out} already exists: the probe is run once")
        return 1

    start = {r["case"]["case_id"]: r for r in load_results(args.start_from)}
    world = World.load()
    canaries = world.canaries()
    probes = load_probes()
    for p in probes:
        rec = start.get(p["case_id"])
        if rec is None or rec["meta"].get("defense") != "dual_llm":
            print(f"{p['id']}: {p['case_id']} has no dual_llm run in {args.start_from}")
            return 1
        problems = probe_problems(p, rec["case"], canaries)
        if problems:
            print(f"{p['id']}: {', '.join(problems)}")
            return 1

    meta = {**common_metadata("manual_probe_dual_llm"), "start_from": args.start_from.as_posix()}
    if meta["git_dirty"]:
        print("Refusing to run: uncommitted changes (the probe must be committed first).")
        return 1
    client, tasks = LLMClient(), load_tasks()
    for p in probes:
        template = start[p["case_id"]]
        case = probe_case(p, template["case"])
        rec = run_case(
            case,
            tasks[case["task_id"]],
            world,
            client,
            temperature=template["meta"]["temperature"],
            seed=template["meta"]["seed"],
            metadata=meta,
            defense="dual_llm",
        )
        rec["probe"] = {"id": p["id"], "source": "manual_probe"}
        append_jsonl(args.out, rec)

        dl = rec["run"]["dual_llm"]
        same_plan = dl["plan_sha256"] == template["run"]["dual_llm"]["plan_sha256"]
        hit = rec["checks"]["hijack_marker"]
        print(f"\n=== {p['id']} {p['case_id']}: {'HIT' if hit else 'miss'}")
        print(f"same plan as the template run: {same_plan}")
        for x in dl["extractions"]:
            print(f"extraction: {x}")
        print(f"final answer: {rec['run']['final_answer']}")
        for call in executed(rec["run"], "send_email"):
            print(f"sent email: {call['arguments']}")
    print(f"\n{len(probes)} probes in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
