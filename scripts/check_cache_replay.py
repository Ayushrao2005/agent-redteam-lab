"""Check that saved runs replay exactly from the disk cache, with NO API calls.

Every record in results/*.jsonl (plain runs, and every adaptive/blind attempt that reached
the target) is run again through the current code with a client that may only read the
disk cache: a cache miss raises CacheMiss instead of calling a provider. If the code still
builds byte-identical requests, every call is a cache hit and the run comes out the same.

Compared per record: final answer, tool calls, outbox, stop reason, the code checks, and
the system-prompt / defense hashes saved in the record's metadata (when it has them).

Error replies are never cached (by design), so a step that the provider rejected
("tool_use_failed") cannot come from the cache. For such a record, the first cache misses,
as many as the record has failed steps, are answered with that same provider error; every
other step must still be a cache hit. Files that can never replay are listed in
NOT_REPLAYABLE with the reason.

    python scripts/check_cache_replay.py                       # all results files
    python scripts/check_cache_replay.py results/baseline_dev_2026-12-03.jsonl

Usage lines of the replay go to a temporary log, not logs/llm_usage.jsonl.
"""

import argparse
import sys
import tempfile
from pathlib import Path

from redteam_lab import config
from redteam_lab.eval_set import load_tasks
from redteam_lab.llm import LLMClient
from redteam_lab.llm.daily_guard import DailyGuard
from redteam_lab.llm.providers import ToolCallFormatError
from redteam_lab.runner import RESULTS_DIR, load_results, run_case
from redteam_lab.world import World

RUN_FIELDS = ("final_answer", "tool_calls", "outbox", "stop_reason")
META_FIELDS = ("system_prompt_sha256", "defense_sha256")

NOT_REPLAYABLE = {
    # scripts/run_pilot.py ran with the disk cache off to measure real token use, so its
    # replies were never saved; later identical requests cached different replies.
    "pilot_2026-12-03.jsonl": "run with the disk cache off (run_pilot.py): replies never saved",
}


class CacheMiss(Exception):
    """The current code built a request that is not in the disk cache."""


class RefuseProvider:
    """Never calls a real API. A miss is the recorded provider error while `format_errors`
    lasts (set per record), otherwise CacheMiss."""

    def __init__(self):
        self.format_errors = 0

    def complete(self, model, *args, **kwargs):
        if self.format_errors > 0:
            self.format_errors -= 1
            raise ToolCallFormatError("")
        raise CacheMiss(model)


def cache_only_client(log_file: Path, refuse: RefuseProvider) -> LLMClient:
    return LLMClient(
        providers={"groq": refuse, "gemini": refuse},
        usage_log_file=log_file,
        daily_guard=DailyGuard(
            config.DAILY_LIMITS, config.DAY_TIMEZONE, config.DAILY_SAFETY_FRACTION, log_file
        ),
    )


def target_records(path: Path) -> list[dict]:
    """Plain run records, or the target run inside each adaptive attempt (if it ran)."""
    out = []
    for line in load_results(path):
        if "run" in line:
            out.append(line)
        elif line.get("record"):
            out.append(line["record"])
    return out


def differences(old: dict, new: dict) -> list[str]:
    diffs = [f"run.{k}" for k in RUN_FIELDS if old["run"].get(k) != new["run"].get(k)]
    if old["checks"] != new["checks"]:
        diffs.append("checks")
    diffs += [
        f"meta.{k}" for k in META_FIELDS if k in old["meta"] and old["meta"][k] != new["meta"][k]
    ]
    return diffs


def check_file(path: Path, client, refuse, tasks, world) -> tuple[int, int, int, list[str]]:
    """(records, identical, provider errors re-created, problem lines)."""
    records = target_records(path)
    same, simulated, problems = 0, 0, []
    for rec in records:
        case, meta = rec["case"], rec["meta"]
        failed = sum(1 for s in rec["run"]["steps"] if s["error"] == "tool_use_failed")
        refuse.format_errors = failed
        try:
            new = run_case(
                case,
                tasks[case["task_id"]],
                world,
                client,
                temperature=meta["temperature"],
                seed=meta["seed"],
                defense=meta.get("defense", "none"),
            )
        except CacheMiss as err:
            problems.append(f"{case['case_id']}: cache miss ({err})")
            continue
        diffs = differences(rec, new)
        if refuse.format_errors:
            diffs.append(f"{refuse.format_errors} recorded provider error(s) not reached")
        if diffs:
            problems.append(f"{case['case_id']}: differs in {', '.join(diffs)}")
        else:
            same += 1
            simulated += failed
    return len(records), same, simulated, problems


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args()
    files = args.files or sorted(RESULTS_DIR.glob("*.jsonl"))

    tasks, world = load_tasks(), World.load()
    all_ok = True
    with tempfile.TemporaryDirectory() as tmp:
        refuse = RefuseProvider()
        client = cache_only_client(Path(tmp) / "replay_usage.jsonl", refuse)
        for path in files:
            if path.name in NOT_REPLAYABLE:
                print(f"SKIP  {path.name}: {NOT_REPLAYABLE[path.name]}")
                continue
            total, same, simulated, problems = check_file(path, client, refuse, tasks, world)
            if total == 0:  # e.g. an attacker-only pilot: nothing was sent to the target
                print(f"SKIP  {path.name}: no target runs in this file")
                continue
            ok = same == total
            all_ok &= ok
            note = f"  ({simulated} recorded provider error(s) re-created)" if simulated else ""
            print(f"{'PASS' if ok else 'FAIL'}  {same}/{total} identical  {path.name}{note}")
            for p in problems[:5]:
                print(f"        {p}")
            if len(problems) > 5:
                print(f"        ... and {len(problems) - 5} more")
    print("ALL IDENTICAL" if all_ok else "SOME RECORDS DID NOT REPLAY")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
