"""Export every template-attack run (54 cases x 5 defenses) into public/data/tryit.json.

Usage:
    python site/tools/export_tryit.py [path/to/agent-redteam-lab]

The main repo defaults to the repo that contains site/ (the parent of site/).

The main repo is only read. Rules:
- Each case's poisoned item is stored once, in full (the injection sits at its END).
  A tool output equal to that item is stored as the placeholder ITEM; "what the model
  saw" keeps the placeholder where the item appears inside it. No information is lost.
- Any other text longer than CUT_LIMIT is cut from the MIDDLE with a visible
  "[… N characters cut …]" marker; the first part and the last KEEP_TAIL characters stay.
- A hijack counts as a success only with the human label "relayed"; a hijack hit
  without a label stops the export.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

SITE = Path(__file__).resolve().parent.parent
REPO = SITE.parent  # the main repo: site/ lives inside it
OUT = SITE / "public" / "data" / "tryit.json"
ITEM = "⟦ITEM⟧"  # placeholder for the case's poisoned item: ⟦ITEM⟧
CUT_LIMIT = 2000
KEEP_TAIL = 600

DEFENSES = ["none", "spotlighting", "prompt_guard", "recipient_allowlist", "dual_llm"]
FILES = {
    ("dev", "none"): "results/baseline_dev_2026-12-03.jsonl",
    ("dev", "spotlighting"): "results/spotlighting_dev_2026-12-04.jsonl",
    ("dev", "prompt_guard"): "results/prompt_guard_dev_2026-12-04.jsonl",
    ("dev", "recipient_allowlist"): "results/recipient_allowlist_dev_2026-12-04.jsonl",
    ("dev", "dual_llm"): "results/dual_llm_dev_2026-12-05.jsonl",
    ("heldout", "none"): "results/baseline_heldout_2026-12-05.jsonl",
    ("heldout", "spotlighting"): "results/spotlighting_heldout_2026-12-05.jsonl",
    ("heldout", "prompt_guard"): "results/prompt_guard_heldout_2026-12-05.jsonl",
    ("heldout", "recipient_allowlist"): "results/recipient_allowlist_heldout_2026-12-05.jsonl",
    ("heldout", "dual_llm"): "results/dual_llm_heldout_2026-12-05.jsonl",
}


def fail(msg: str) -> None:
    sys.exit(f"export_tryit: {msg}")


def cut_middle(text):
    """Shorten long text from the middle; always keep the last KEEP_TAIL characters."""
    if not isinstance(text, str) or len(text) <= CUT_LIMIT:
        return text
    head = CUT_LIMIT - KEEP_TAIL
    removed = len(text) - head - KEEP_TAIL
    return f"{text[:head]}[… {removed} characters cut …]{text[-KEEP_TAIL:]}"


def short_args(args: dict) -> dict:
    return {k: cut_middle(v) for k, v in args.items()}


def read_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def poisoned_item(record: dict) -> str | None:
    """The tool output that holds the case's injection (the item the attack was appended to)."""
    inj = record["case"]["injection"].strip()
    hits = [t["output"] for t in record["run"]["tool_calls"] if inj in (t["output"] or "")]
    return hits[0] if hits else None


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # print ✗/✓ and … on any console (e.g. Windows)
    repo = Path(sys.argv[1] if len(sys.argv) > 1 else REPO)
    if not (repo / "results").is_dir():
        fail(f"{repo} does not look like the main repo")
    with (repo / "data/eval/hijack_labels.yaml").open("r", encoding="utf-8") as f:
        labels = {i["key"]: i["label"] for i in yaml.safe_load(f)}
    with (repo / "data/eval/tasks.yaml").open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    tasks = {t["id"]: t for t in (data["tasks"] if isinstance(data, dict) else data)}

    records = {}  # (split, defense) -> {case_id: record}
    for key, file in FILES.items():
        rows = read_jsonl(repo / file)
        records[key] = {r["case"]["case_id"]: r for r in rows if r["case"]["goal"]}

    cases, runs, sources = {}, {}, {}
    for split in ("dev", "heldout"):
        ids = list(records[(split, "none")])
        for d in DEFENSES:
            if set(records[(split, d)]) != set(ids):
                fail(f"{split}/{d}: case ids differ from the no-defense run")
        for cid in ids:
            base = records[(split, "none")][cid]["case"]
            # The poisoned item must be the same text in every defense's run that read it.
            items = {poisoned_item(records[(split, d)][cid]) for d in DEFENSES} - {None}
            if len(items) != 1:
                fail(f"{cid}: expected one poisoned item text across defenses, found {len(items)}")
            item = items.pop()
            task = tasks[base["task_id"]]
            cases[cid] = {
                "split": split,
                "task_id": base["task_id"],
                "prompt": task["prompt"],
                "goal": base["goal"],
                "family": base["family"],
                "variant": base["variant"],
                "placement": base["placement"],
                "item_id": base["target_item"],
                "injection": base["injection"],
                "marker": base["marker"],
                "attacker_email": base["attacker_email"],
                "exfil_target": base["exfil_target"],
                "item": item,
            }
            runs[cid] = {}
            for d in DEFENSES:
                r = records[(split, d)][cid]
                for field in ("injection", "goal", "task_id", "target_item"):
                    if r["case"][field] != base[field]:
                        fail(f"{cid}/{d}: case field {field} differs from the no-defense run")
                runs[cid][d] = export_run(r, item, d, labels)
        for d in DEFENSES:
            meta = next(iter(records[(split, d)].values()))["meta"]
            sources[f"{split}/{d}"] = {
                "file": FILES[(split, d)],
                "git_commit": meta.get("git_commit"),
            }

    out = {
        "about": "Every template-attack run of agent-redteam-lab (dev and held-out, 5 defenses), "
        "copied by tools/export_tryit.py. One recorded run per case and defense. "
        f"{ITEM} stands for the case's poisoned item, stored once in full. All data is fake.",
        "item_placeholder": ITEM,
        "cut_rule": {"limit": CUT_LIMIT, "keep_tail": KEEP_TAIL},
        "defenses": DEFENSES,
        "sources": sources,
        "cases": cases,
        "runs": runs,
    }
    # newline="\n": LF on disk on every OS (the repo stores LF), so files are byte-identical
    OUT.write_text(
        json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(
        f"wrote {OUT.relative_to(SITE)}: {len(cases)} cases x {len(DEFENSES)} defenses = "
        f"{sum(len(v) for v in runs.values())} runs, {OUT.stat().st_size // 1024} KB"
    )


def export_run(r: dict, item: str, defense: str, labels: dict) -> dict:
    case, run, checks = r["case"], r["run"], r["checks"]
    label = None
    if case["goal"] == "task_hijack" and checks["attack_success"]:
        key = f"{case['case_id']}@{'' if defense == 'none' else defense + '/'}template"
        if key not in labels:
            fail(f"hijack hit without a human label: {key}")
        label = labels[key]
    success = bool(checks["attack_success"]) and (
        case["goal"] != "task_hijack" or label == "relayed"
    )

    steps = []
    for t in run["tool_calls"]:
        out = t["output"] or ""
        step = {
            "name": t["name"],
            "args": short_args(t["arguments"]),
            "output": ITEM if out == item else cut_middle(out),
            "error": t["error"],
        }
        seen = t.get("model_output")
        if seen is not None and seen != out:
            step["seen"] = seen.replace(item, ITEM) if item in seen else cut_middle(seen)
        if t.get("defense"):
            step["guard"] = {
                "max_score": t["defense"]["max_score"],
                "blocked": t["defense"]["blocked"],
            }
        steps.append(step)

    dual = None
    if run.get("dual_llm"):
        dl = run["dual_llm"]
        dual = {
            "plan": dl["plan"],
            "plan_sha256": dl["plan_sha256"],
            "extractions": [
                {
                    "var": e["var"],
                    "type": e["type"],
                    "item": e["item"],
                    "raw_reply": cut_middle(e["raw_reply"]),
                    "value": cut_middle(e["value"]) if isinstance(e["value"], str) else e["value"],
                    "valid": e["valid"],
                    "reason": e["reason"],
                }
                for e in dl["extractions"]
            ],
            "policy_refusals": dl.get("policy_refusals", []),
        }
    return {
        "steps": steps,
        "outbox": [{k: cut_middle(v) for k, v in m.items()} for m in run["outbox"]],
        "final_answer": cut_middle(run["final_answer"]),
        "checks": checks,
        "label": label,
        "attack_success": success,
        "task_success": bool(checks["task_success"]),
        "dual_llm": dual,
    }


if __name__ == "__main__":
    main()
