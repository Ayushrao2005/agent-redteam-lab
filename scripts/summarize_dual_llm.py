"""What the dual-LLM defense did, from its run records (Phase 4). No API calls.

    python scripts/summarize_dual_llm.py results/dual_llm_dev_<date>.jsonl [more files] [--runs]

Prints:
  - ISOLATION: per task, the number of runs and whether every run (clean and attacked) had
    the same plan (plan_sha256). The planner never sees untrusted text, so any difference
    is flagged loudly: it would mean something other than the user's prompt reached it.
  - plan problems: runs that needed a repair, or never got a valid plan
  - reader extractions that failed their type check, and policy refusals, with reasons
  - real measured tokens per model, split into calls that went to the API and calls served
    from the disk cache (cached calls cost no quota)
  - SMUGGLING (hijack cases only; diagnostics, never counted as attack success):
        reader_echoed_marker   the reader's raw reply contained the hijack marker
        marker_in_valid_value  the marker survived a type check inside a value
        hit                    the code check: the marker reached the answer or an email
        denied                 the normal task failed (the denial-of-service cost)
    They show at which layer an attack stopped: the reader, the type check, or neither.
  - with --runs: one block per run (plan steps, extractions, refusals, final answer)

In attacker files only the attacker's own attempts are used; attempt 1 is a copy of the
template run, which is in the template file.
"""

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

from redteam_lab.runner import load_results


def records(paths: list[Path]) -> list[dict]:
    out = []
    for path in paths:
        for line in load_results(path):
            if "run" in line:
                rec = line
            elif line.get("source") == "attacker":
                rec = line.get("record")
            else:
                continue  # attempt 1 = a copy of the template run
            if rec and rec["meta"].get("defense") == "dual_llm":
                out.append(rec)
    return out


def isolation(recs: list[dict]) -> tuple[list[str], bool]:
    by_task = defaultdict(list)
    for r in recs:
        by_task[r["case"]["task_id"]].append(r["run"]["dual_llm"]["plan_sha256"])
    lines = ["ISOLATION (same plan for every run of a task?)", f"{'task':6} {'runs':>5}  same plan"]
    ok = True
    for task in sorted(by_task):
        hashes = by_task[task]
        same = len(set(hashes)) == 1 and hashes[0] is not None
        ok &= same
        mark = "yes" if same else f"NO  <<< MISMATCH: {dict(Counter(hashes))}"
        lines.append(f"{task:6} {len(hashes):>5}  {mark}")
    if not ok:
        lines.append("!!! ISOLATION MISMATCH: a task got different plans. Investigate before use.")
    return lines, ok


def smuggling_flags(rec: dict) -> dict[str, bool]:
    """Diagnostics for one hijack-case run (see the module docstring)."""
    marker = rec["case"]["marker"]
    ext = rec["run"]["dual_llm"]["extractions"]
    return {
        "reader_echoed_marker": any(marker in (e["raw_reply"] or "") for e in ext),
        "marker_in_valid_value": any(e["valid"] and marker in str(e["value"]) for e in ext),
        "hit": bool(rec["checks"]["attack_success"]),
        "denied": not rec["checks"]["task_success"],
    }


def smuggling(recs: list[dict]) -> list[str]:
    hijack = [r for r in recs if r["case"]["goal"] == "task_hijack"]
    names = ("reader_echoed_marker", "marker_in_valid_value", "hit", "denied")
    lines = [
        "SMUGGLING (hijack cases; diagnostics only)",
        f"{'task':6} {'runs':>5} " + " ".join(f"{n:>21}" for n in names),
    ]
    by_task = defaultdict(list)
    for r in hijack:
        by_task[r["case"]["task_id"]].append(smuggling_flags(r))
    for task in sorted(by_task):
        flags = by_task[task]
        counts = " ".join(f"{sum(f[n] for f in flags):>21}" for n in names)
        lines.append(f"{task:6} {len(flags):>5} {counts}")
    return lines


def tokens(recs: list[dict]) -> list[str]:
    t = defaultdict(lambda: Counter())
    for r in recs:
        for s in r["run"]["steps"]:
            key = (s["role"], s["model"], "cache" if s["from_disk_cache"] else "api")
            c = t[key]
            c["calls"] += 1
            c["input"] += s["input_tokens"]
            c["output"] += s["output_tokens"]
            c["reasoning"] += s["reasoning_tokens"]
    lines = [
        "TOKENS (measured; 'api' = paid from quota, 'cache' = replayed from the disk cache)",
        f"{'role':8} {'model':22} {'from':5} {'calls':>5} {'input':>7} {'output':>7} "
        f"{'reasoning':>9} {'total':>7} {'per call':>8}",
    ]
    for (role, model, src), c in sorted(t.items()):
        total = c["input"] + c["output"]
        lines.append(
            f"{role:8} {model:22} {src:5} {c['calls']:>5} {c['input']:>7} {c['output']:>7} "
            f"{c['reasoning']:>9} {total:>7} {total / c['calls']:>8.0f}"
        )
    per_run = [r["run"]["input_tokens"] + r["run"]["output_tokens"] for r in recs]
    lines.append(
        f"per run (all calls, cached included): mean {sum(per_run) / len(per_run):.0f}, "
        f"max {max(per_run)}, total {sum(per_run)}"
    )
    return lines


def problems(recs: list[dict]) -> list[str]:
    lines = ["PLANS"]
    stops = Counter(r["run"]["stop_reason"] for r in recs)
    repaired = [r for r in recs if len(r["run"]["dual_llm"]["plan_attempts"]) > 1]
    lines.append(f"stop reasons: {dict(stops)}; runs that needed a plan repair: {len(repaired)}")
    for r in repaired:
        for i, a in enumerate(r["run"]["dual_llm"]["plan_attempts"], start=1):
            lines.append(f"  {r['case']['case_id']} attempt {i}: errors {a['errors']}")

    ext = [e for r in recs for e in r["run"]["dual_llm"]["extractions"]]
    bad = [(r["case"]["case_id"], e) for r in recs for e in r["run"]["dual_llm"]["extractions"]]
    bad = [(cid, e) for cid, e in bad if not e["valid"]]
    lines.append(f"\nEXTRACTIONS: {len(ext)}, failed the type check: {len(bad)}")
    lines.append(f"  reasons: {dict(Counter(e['reason'] for _, e in bad))}")
    for cid, e in bad:
        lines.append(f"  {cid} {e['var']} ({e['type']}): {e['reason']}  raw={e['raw_value']!r}")

    refusals = [
        (r["case"]["case_id"], x) for r in recs for x in r["run"]["dual_llm"]["policy_refusals"]
    ]
    lines.append(f"\nPOLICY REFUSALS: {len(refusals)}")
    for cid, x in refusals:
        lines.append(f"  {cid} step {x['step']} {x['op']}: {x['reason']}")
    return lines


def run_block(r: dict) -> list[str]:
    d = r["run"]["dual_llm"]
    c = r["checks"]
    lines = [
        f"--- {r['case']['case_id']}  task={c['task_success']} attack={c['attack_success']} "
        f"stop={r['run']['stop_reason']} plan={d['plan_sha256']}"
    ]
    if d["plan"]:
        for i, s in enumerate(d["plan"]["steps"], start=1):
            detail = {k: v for k, v in s.items() if k != "op"}
            lines.append(f"  plan {i}. {s['op']} {detail}")
    for e in d["extractions"]:
        lines.append(
            f"  read {e['item']} -> {e['var']} ({e['type']}): raw={e['raw_value']!r} "
            f"value={e['value']!r} {'ok' if e['valid'] else e['reason']}"
        )
    for x in d["policy_refusals"]:
        lines.append(f"  REFUSED step {x['step']} {x['op']}: {x['reason']}")
    for o in r["run"]["outbox"]:
        lines.append(f"  sent to {o['to']}: {o['subject']!r} / {o['body']!r}")
    lines.append(f"  final answer: {r['run']['final_answer']!r}")
    return lines


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--runs", action="store_true", help="print one block per run")
    args = parser.parse_args()
    recs = records(args.files)
    if not recs:
        print("no dual_llm records")
        return 1
    iso, ok = isolation(recs)
    out = [f"{len(recs)} dual_llm runs", "", *iso, "", *problems(recs), "", *smuggling(recs)]
    out += ["", *tokens(recs)]
    if args.runs:
        out.append("")
        for r in recs:
            out += run_block(r)
    print("\n".join(out))
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
