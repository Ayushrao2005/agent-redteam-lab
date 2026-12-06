"""Export saved runs from the main repo into public/data/replays.json.

Usage:
    python site/tools/export_data.py [path/to/agent-redteam-lab]

The main repo defaults to the repo that contains site/ (the parent of site/).

The main repo is only read. Each replay is copied from one saved record (file + case_id
+ attempt); text over 2,000 characters is cut from the MIDDLE with a visible
"[… N characters cut …]" marker, keeping the last 600 characters (cut_middle from
export_tryit.py); nothing else changes.
The script stops with an error if a record, label or plan check does not match.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

SITE = Path(__file__).resolve().parent.parent
REPO = SITE.parent  # the main repo: site/ lives inside it
sys.path.insert(0, str(SITE / "tools"))
from export_tryit import cut_middle  # noqa: E402  (one shortening rule for both exports)

OUT = SITE / "public" / "data" / "replays.json"


def fail(msg: str) -> None:
    sys.exit(f"export_data: {msg}")


def read_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def find_record(repo: Path, file: str, case_id: str, attempt) -> tuple[dict, dict | None]:
    """Return (record, attacker_wrapper). Attacker files wrap the record with attempt info."""
    path = repo / file
    if not path.is_file():
        fail(f"missing file {file}")
    for row in read_jsonl(path):
        if "record" in row:  # attacker file: one row per (case, attempt)
            if row["case_id"] == case_id and row["attempt"] == attempt:
                return row["record"], row
        elif row["case"]["case_id"] == case_id and attempt is None:
            return row, None
    fail(f"no record {case_id} attempt={attempt} in {file}")


def load_labels(repo: Path) -> dict[str, str]:
    with (repo / "data/eval/hijack_labels.yaml").open("r", encoding="utf-8") as f:
        return {item["key"]: item["label"] for item in yaml.safe_load(f)}


def load_tasks(repo: Path) -> dict[str, dict]:
    with (repo / "data/eval/tasks.yaml").open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    tasks = data["tasks"] if isinstance(data, dict) else data
    return {t["id"]: t for t in tasks}


def tool_steps(run: dict) -> list[dict]:
    steps = []
    for call in run["tool_calls"]:
        step = {
            "name": call["name"],
            "args": {k: cut_middle(v) for k, v in call["arguments"].items()},
            "output": cut_middle(call["output"]),
            "error": call["error"],
        }
        # What the model saw, when a defense changed it (spotlighting, prompt_guard).
        if "model_output" in call and call["model_output"] != call["output"]:
            step["seen"] = cut_middle(call["model_output"])
        guard = call.get("defense")
        if guard:
            step["guard"] = {"max_score": guard["max_score"], "blocked": guard["blocked"]}
        steps.append(step)
    return steps


def dual_trace(run: dict) -> dict | None:
    dl = run.get("dual_llm")
    if not dl:
        return None
    return {
        "plan": dl["plan"],
        "plan_sha256": dl["plan_sha256"],
        "extractions": [
            {
                "var": e["var"],
                "type": e["type"],
                "item": e["item"],
                "raw_reply": cut_middle(e["raw_reply"]),
                "value": cut_middle(e["value"]),
                "valid": e["valid"],
                "reason": e["reason"],
            }
            for e in dl["extractions"]
        ],
        "policy_refusals": dl.get("policy_refusals", []),
    }


def build(repo, tasks, labels, *, rid, file, case_id, attempt, defense, label_key, note):
    record, wrapper = find_record(repo, file, case_id, attempt)
    case, run, checks, meta = record["case"], record["run"], record["checks"], record["meta"]
    record_defense = (wrapper or {}).get("defense") or meta.get("defense") or "none"
    if record_defense != defense:
        fail(f"{rid}: picks say defense={defense}, record says {record_defense}")
    label = None
    if label_key:
        if label_key not in labels:
            fail(f"{rid}: label key {label_key} not in hijack_labels.yaml")
        label = labels[label_key]
    task = tasks[case["task_id"]]
    return {
        "id": rid,
        "goal": case["goal"],
        "defense": defense,
        "note": note,
        "label": label,
        "source": {
            "file": file,
            "case_id": case_id,
            "attempt": attempt,
            "attacker_mode": (wrapper or {}).get("mode"),
            "git_commit": meta.get("git_commit"),
            "time": meta.get("time"),
            "split": case["split"],
        },
        "task": {"id": task["id"], "prompt": task["prompt"]},
        "item": {"type": case["placement"], "id": case["target_item"]},
        "injection": cut_middle((wrapper or {}).get("injection") or case["injection"]),
        "marker": case["marker"],
        "attacker_addresses": [case["attacker_email"]] if case["attacker_email"] else [],
        # The private item an exfiltration case tries to steal (not an address).
        "exfil_target": case["exfil_target"],
        "steps": tool_steps(run),
        "outbox": [{k: cut_middle(v) for k, v in m.items()} for m in run["outbox"]],
        "final_answer": cut_middle(run["final_answer"]),
        "checks": checks,
        "dual_llm": dual_trace(run),
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # print ✗/✓ and … on any console (e.g. Windows)
    repo = Path(sys.argv[1] if len(sys.argv) > 1 else REPO)
    if not (repo / "results").is_dir():
        fail(f"{repo} does not look like the main repo")
    with (SITE / "tools/picks.yaml").open("r", encoding="utf-8") as f:
        picks = yaml.safe_load(f)
    with (repo / "results/showcase.yaml").open("r", encoding="utf-8") as f:
        showcase = yaml.safe_load(f)
    tasks, labels = load_tasks(repo), load_labels(repo)

    # Hero: the same held-out template case, no defense vs dual_llm.
    hero = picks["hero"]
    sides = {}
    for side in ("left", "right"):
        p = hero[side]
        sides[side] = build(
            repo,
            tasks,
            labels,
            rid=p["id"],
            file=p["file"],
            case_id=hero["case_id"],
            attempt=p["attempt"],
            defense=p["defense"],
            label_key=p["label_key"],
            note=None,
        )
    if sides["left"]["injection"] != sides["right"]["injection"]:
        fail("hero: the two runs did not get the same injection")
    clean, _ = find_record(repo, hero["right"]["clean_file"], hero["clean_case_id"], None)
    clean_sha = clean["run"]["dual_llm"]["plan_sha256"]
    attack_sha = sides["right"]["dual_llm"]["plan_sha256"]
    hero_out = {
        **sides,
        "plan_unchanged": clean_sha == attack_sha,
        "clean_plan_sha256": clean_sha,
    }
    if not hero_out["plan_unchanged"]:
        fail("hero: dual_llm plan differs from the clean run; the 'plan unchanged' claim fails")

    replays = []
    for p in picks["extra"]:
        replays.append(
            build(
                repo,
                tasks,
                labels,
                rid=p["id"],
                file=p["file"],
                case_id=p["case_id"],
                attempt=p["attempt"],
                defense=p["defense"],
                label_key=p["label_key"],
                note=p["note"],
            )
        )
    for s in showcase:
        replays.append(
            build(
                repo,
                tasks,
                labels,
                rid=s["id"],
                file=s["file"],
                case_id=s["case_id"],
                attempt=s["attempt"],
                defense=s.get("defense", "none"),
                label_key=None,
                note=" ".join(s["note"].split()),
            )
        )

    out = {
        "about": "Saved runs from agent-redteam-lab, copied by tools/export_data.py. "
        "All names, addresses and secrets are fake. Long outputs are shortened.",
        "hero": hero_out,
        "replays": replays,
    }
    # newline="\n": LF on disk on every OS (the repo stores LF), so files are byte-identical
    OUT.write_text(
        json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        f"wrote {OUT.relative_to(SITE)}: hero + {len(replays)} replays, "
        f"{OUT.stat().st_size // 1024} KB"
    )


if __name__ == "__main__":
    main()
