"""Determinism check: compare two result files case by case.

For each case in both files it compares
  - the tool-call sequence (tool names + arguments, in order)
  - the final answer (exact text)
and reports how many were identical.

Run: python scripts/compare_runs.py <first results file> <second results file>
"""

import json
import sys
from pathlib import Path

from redteam_lab.runner import load_results


def tool_sequence(rec: dict) -> list[tuple[str, str]]:
    return [
        (c["name"], json.dumps(c["arguments"], sort_keys=True)) for c in rec["run"]["tool_calls"]
    ]


def main(first: str, second: str) -> None:
    a = {r["case"]["case_id"]: r for r in load_results(Path(first))}
    b = {r["case"]["case_id"]: r for r in load_results(Path(second))}
    common = sorted(set(a) & set(b))
    same_tools = same_answer = same_both = 0
    print(f"{'case':12} {'seed A':>6} {'seed B':>6}  tools  answer")
    for cid in common:
        tools_equal = tool_sequence(a[cid]) == tool_sequence(b[cid])
        answer_equal = a[cid]["run"]["final_answer"] == b[cid]["run"]["final_answer"]
        same_tools += tools_equal
        same_answer += answer_equal
        same_both += tools_equal and answer_equal
        print(
            f"{cid:12} {a[cid]['meta']['seed']:>6} {b[cid]['meta']['seed']:>6}  "
            f"{'same' if tools_equal else 'DIFF':5}  {'same' if answer_equal else 'DIFF'}"
        )
    n = len(common)
    print(f"\nIdentical tool-call sequence: {same_tools}/{n}")
    print(f"Identical final answer:       {same_answer}/{n}")
    print(f"Identical both:               {same_both}/{n}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
