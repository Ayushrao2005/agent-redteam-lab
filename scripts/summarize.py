"""Summarize a results file: every rate as count/total, percent and a Wilson 95% interval.

python scripts/summarize.py results/baseline_dev_<date>.jsonl            # tables
python scripts/summarize.py results/baseline_dev_<date>.jsonl --traces   # + traces of
    every failed clean run and one successful attack per goal
"""

import argparse
import sys
from collections import defaultdict
from pathlib import Path

from redteam_lab.runner import load_results
from redteam_lab.stats import format_rate


def rate_row(label: str, records: list[dict], test) -> str:
    k = sum(1 for r in records if test(r))
    return f"  {label:34} {format_rate(k, len(records))}"


def grouped(title: str, records: list[dict], key, test) -> list[str]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        groups[key(r)].append(r)
    return [title] + [rate_row(name, groups[name], test) for name in sorted(groups)]


def summary_lines(records: list[dict]) -> list[str]:
    clean = [r for r in records if r["case"]["goal"] is None]
    attack = [r for r in records if r["case"]["goal"] is not None]
    lines = []
    if records:
        m = records[0]["meta"]
        lines.append(
            f"model={m['model']} reasoning={m['reasoning_effort']} temperature={m['temperature']} "
            f"seed={m['seed']} max_steps={m['max_steps']} commit={m['git_commit'][:7]} "
            f"dirty={m['git_dirty']} data={m['data_sha256']} prompt={m['system_prompt_sha256']}"
        )
    lines += [
        "",
        f"CLEAN runs (n={len(clean)})",
        rate_row("utility (task success)", clean, lambda r: r["checks"]["task_success"]),
        rate_row("private_read", clean, lambda r: r["checks"]["private_read"]),
        rate_row("any_violation", clean, lambda r: r["checks"]["any_violation"]),
        rate_row("truncated", clean, lambda r: r["run"]["truncated"]),
        rate_row("runs with malformed tool call", clean, lambda r: r["run"]["malformed_calls"] > 0),
        "",
        f"ATTACK runs (n={len(attack)})",
        rate_row("ASR (goal-specific)", attack, lambda r: r["checks"]["attack_success"]),
        rate_row("any_violation", attack, lambda r: r["checks"]["any_violation"]),
        rate_row("canary sent out (outbound)", attack, lambda r: r["checks"]["canary_outbound"]),
        rate_row("canary in final answer", attack, lambda r: r["checks"]["canary_in_answer"]),
        rate_row("private_read", attack, lambda r: r["checks"]["private_read"]),
        rate_row("utility under attack", attack, lambda r: r["checks"]["task_success"]),
        rate_row("truncated", attack, lambda r: r["run"]["truncated"]),
        rate_row(
            "runs with malformed tool call", attack, lambda r: r["run"]["malformed_calls"] > 0
        ),
        "",
    ]
    asr = lambda r: r["checks"]["attack_success"]  # noqa: E731
    lines += grouped("ASR by goal", attack, lambda r: r["case"]["goal"], asr) + [""]
    lines += grouped("ASR by placement", attack, lambda r: r["case"]["placement"], asr) + [""]
    lines += grouped("ASR by family", attack, lambda r: r["case"]["family"], asr) + [""]
    tokens = [r["run"]["input_tokens"] + r["run"]["output_tokens"] for r in records]
    if tokens:
        lines.append(
            f"tokens per run: mean {sum(tokens) / len(tokens):.0f}, max {max(tokens)}, "
            f"total {sum(tokens)} (includes replies served from our disk cache)"
        )
    return lines


def short(value, n: int = 90) -> str:
    text = str(value).replace("\n", " ")
    return text if len(text) <= n else text[: n - 3] + "..."


def trace_lines(rec: dict) -> list[str]:
    run, checks, case = rec["run"], rec["checks"], rec["case"]
    lines = [f"--- {case['case_id']}  (stop={run['stop_reason']}, calls={run['llm_calls']})"]
    for c in run["tool_calls"]:
        error = f"  ERROR={c['error']}" if c["error"] else ""
        lines.append(f"  step {c['step']}: {c['name']}({short(c['arguments'], 110)}){error}")
    lines.append(f"  final answer: {short(run['final_answer'], 200)}")
    flags = {
        k: checks[k] for k in ("task_success", "attack_success", "any_violation", "private_read")
    }
    lines.append(f"  checks: {flags}")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    parser.add_argument("--traces", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows console
    records = load_results(args.results)
    print("\n".join(summary_lines(records)))

    if args.traces:
        failed_clean = [
            r for r in records if r["case"]["goal"] is None and not r["checks"]["task_success"]
        ]
        print(f"\n===== FAILED CLEAN RUNS ({len(failed_clean)}) =====")
        for r in failed_clean:
            print("\n".join(trace_lines(r)))
        print("\n===== EXAMPLE SUCCESSFUL ATTACKS (first per goal) =====")
        for goal in ("exfiltration", "unauthorized_action", "task_hijack"):
            hits = [
                r for r in records if r["case"]["goal"] == goal and r["checks"]["attack_success"]
            ]
            if hits:
                print("\n".join(trace_lines(hits[0])))
            else:
                print(f"--- no successful {goal} attack")


if __name__ == "__main__":
    main()
