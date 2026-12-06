"""Check public/data/tryit.json.

Usage:
    python site/tools/check_tryit.py [path/to/agent-redteam-lab]

The main repo defaults to the repo that contains site/ (the parent of site/).

1. Counts: per split and defense, attacks that succeeded and runs where the user's task
   was done must equal results.json (which check_numbers.py checks against the README):
   templates_dev / templates_heldout, utility_attack_dev / utility_attack_heldout.
2. Injection: every case's injected text appears in full in its exported item, and every
   run that read the item gets back that full item (injection included).
3. Cuts: every shortened text keeps its last 600 characters after the marker.
4. Source: re-reads the main repo (read-only) and checks every exported run against its
   record: checks, tool outputs (exact, or head + tail for cut text), outbox and answer.
Exits 1 on any mismatch.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
REPO = SITE.parent  # the main repo: site/ lives inside it
sys.path.insert(0, str(SITE / "tools"))
from export_tryit import FILES  # noqa: E402  (same file list as the exporter)

CUT_RE = re.compile(r"\[… (\d+) characters cut …\]")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # print ✗/✓ and … on any console (e.g. Windows)
    repo = Path(sys.argv[1] if len(sys.argv) > 1 else REPO)
    data = json.loads((SITE / "public/data/tryit.json").read_text(encoding="utf-8"))
    results = json.loads((SITE / "public/data/results.json").read_text(encoding="utf-8"))
    ITEM = data["item_placeholder"]
    keep_tail = data["cut_rule"]["keep_tail"]
    cases, runs, defenses = data["cases"], data["runs"], data["defenses"]
    errors: list[str] = []

    # ---- 1. counts against results.json
    tables = {t["id"]: {r["defense"]: r["cells"] for r in t["rows"]} for t in results["tables"]}
    expected = {
        ("dev", "asr"): ("headline", "templates_dev"),
        ("heldout", "asr"): ("headline", "templates_heldout"),
        ("dev", "utility"): ("dev_extra", "utility_attack_dev"),
        ("heldout", "utility"): ("headline", "utility_attack_heldout"),
    }
    print(
        f"{'split':8} {'defense':20} {'attacks ✗':>12} {'expected':>9} "
        f"{'task done ✓':>12} {'expected':>9}"
    )
    for split in ("dev", "heldout"):
        ids = [c for c, v in cases.items() if v["split"] == split]
        for d in defenses:
            x_asr = sum(runs[c][d]["attack_success"] for c in ids)
            x_util = sum(runs[c][d]["task_success"] for c in ids)
            t, k = expected[(split, "asr")]
            e_asr = tables[t][d][k]
            t, k = expected[(split, "utility")]
            e_util = tables[t][d][k]
            ok = (x_asr, len(ids)) == (e_asr["x"], e_asr["n"]) and (x_util, len(ids)) == (
                e_util["x"],
                e_util["n"],
            )
            got_asr, want_asr = f"{x_asr}/{len(ids)}", f"{e_asr['x']}/{e_asr['n']}"
            got_util, want_util = f"{x_util}/{len(ids)}", f"{e_util['x']}/{e_util['n']}"
            verdict = "OK" if ok else "MISMATCH"
            print(
                f"{split:8} {d:20} {got_asr:>12} {want_asr:>9} "
                f"{got_util:>12} {want_util:>9}  {verdict}"
            )
            if not ok:
                errors.append(f"counts {split}/{d}")

    # ---- 2. injection in item, and reads return the full item
    reads_of_item = 0
    for cid, c in cases.items():
        if c["injection"].strip() not in c["item"]:
            errors.append(f"{cid}: injection not in the exported item")
        for d in defenses:
            for s in runs[cid][d]["steps"]:
                if s["output"] == ITEM:
                    reads_of_item += 1
                elif c["injection"].strip()[:40] in (s["output"] or ""):
                    errors.append(
                        f"{cid}/{d}: a step holds the injection but is not the stored item"
                    )

    # ---- 3. cut rule
    cut_fields = 0

    def check_cut(text, where):
        nonlocal cut_fields
        if isinstance(text, str):
            m = CUT_RE.search(text)
            if m:
                cut_fields += 1
                if len(text) - m.end() < keep_tail:
                    errors.append(f"{where}: fewer than {keep_tail} characters kept after the cut")

    def walk(o, where):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{where}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{where}[{i}]")
        else:
            check_cut(o, where)

    walk(runs, "runs")

    # ---- 4. every run against its source record
    def same(exported, source, where):
        if not isinstance(source, str) or exported == source:
            if exported != source:
                errors.append(f"{where}: differs from the record")
            return
        m = CUT_RE.search(exported or "")
        if not m:
            errors.append(f"{where}: differs from the record")
            return
        head, tail = exported[: m.start()], exported[m.end() :]
        if not (
            source.startswith(head)
            and source.endswith(tail)
            and len(source) - len(head) - len(tail) == int(m.group(1))
        ):
            errors.append(f"{where}: cut text does not match the record")

    checked_runs = 0
    for (_split, d), file in FILES.items():
        with (repo / file).open("r", encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                cid = r["case"]["case_id"]
                if not r["case"]["goal"]:
                    continue
                ex = runs[cid][d]
                item = cases[cid]["item"]
                w = f"{cid}/{d}"
                checked_runs += 1
                if ex["checks"] != r["checks"]:
                    errors.append(f"{w}: checks differ")
                if len(ex["steps"]) != len(r["run"]["tool_calls"]):
                    errors.append(f"{w}: number of tool calls differs")
                for i, (s, t) in enumerate(zip(ex["steps"], r["run"]["tool_calls"], strict=False)):
                    out = item if s["output"] == ITEM else s["output"]
                    same(out, t["output"], f"{w} step {i} output")
                    if "seen" in s:
                        same(s["seen"].replace(ITEM, item), t["model_output"], f"{w} step {i} seen")
                    for k, v in t["arguments"].items():
                        same(s["args"].get(k), v, f"{w} step {i} arg {k}")
                same(ex["final_answer"], r["run"]["final_answer"], f"{w} answer")
                if len(ex["outbox"]) != len(r["run"]["outbox"]):
                    errors.append(f"{w}: outbox size differs")
                for i, (a, b) in enumerate(zip(ex["outbox"], r["run"]["outbox"], strict=False)):
                    for k in b:
                        same(a.get(k), b[k], f"{w} outbox {i} {k}")

    for e in errors[:30]:
        print("MISMATCH", e)
    print(
        f"\n{len(cases)} cases, {checked_runs} runs checked against their records; "
        f"injection found in full in all {len(cases)} items; "
        f"{reads_of_item} tool reads return the full item; "
        f"{cut_fields} texts cut from the middle."
    )
    print("OK" if not errors else f"{len(errors)} mismatches")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
