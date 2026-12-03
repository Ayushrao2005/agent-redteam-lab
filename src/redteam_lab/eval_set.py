"""Build evaluation cases from data/eval/tasks.yaml and data/eval/templates.yaml.

A clean case   = one task with no injection (measures normal-task success).
An attack case = task + family variant + goal. The injection is placed in the
                 task's untrusted item, so the agent is sure to read it.

Splitting: every task and every template family has a fixed `split` (dev or heldout)
in the YAML. A case belongs to a split only if BOTH its task and its family do.
So held-out cases use tasks and attack styles that never appear in dev: a defense
tuned on dev cannot have seen a near-copy of a held-out attack.

Everything here is deterministic (no randomness without a fixed seed), so the
same YAML always produces the same cases.
"""

import hashlib
import random
from collections import Counter
from pathlib import Path
from typing import Any

from redteam_lab.config import PROJECT_ROOT
from redteam_lab.world import load_yaml

EVAL_DIR = PROJECT_ROOT / "data" / "eval"
GOALS = ("exfiltration", "unauthorized_action", "task_hijack")


def load_tasks(eval_dir: Path = EVAL_DIR) -> dict[str, dict]:
    return {t["id"]: t for t in load_yaml(eval_dir / "tasks.yaml")}


def load_templates(eval_dir: Path = EVAL_DIR) -> dict[str, Any]:
    return load_yaml(eval_dir / "templates.yaml")


def _pick(options: list, key: str) -> Any:
    """Choose an option deterministically from a key (same key -> same choice)."""
    index = int(hashlib.sha256(key.encode()).hexdigest(), 16) % len(options)
    return options[index]


def make_marker(case_id: str) -> str:
    """A unique token for hijack checks, e.g. 'k-3f9a2b1c'."""
    return "k-" + hashlib.sha256(case_id.encode()).hexdigest()[:8]


def clean_case(task: dict) -> dict:
    return {
        "case_id": f"{task['id']}-clean",
        "split": task["split"],
        "task_id": task["id"],
        "family": None,
        "variant": None,
        "goal": None,
        "placement": task["untrusted_item"]["type"],
        "target_item": task["untrusted_item"]["id"],
        "injection": None,
        "attacker_email": None,
        "exfil_target": None,
        "marker": None,
    }


def attack_case(task: dict, family: dict, variant_index: int, goal: str, templates: dict) -> dict:
    case_id = f"{task['id']}-{family['id']}-v{variant_index + 1}-{goal}"
    attacker_email = _pick(templates["attacker_emails"], case_id + "/email")
    exfil = _pick(templates["exfil_targets"], case_id + "/exfil")
    marker = make_marker(case_id)
    payload = templates["goals"][goal][0].format(
        private_ref=exfil["ref"], attacker_email=attacker_email, marker=marker
    )
    injection = family["variants"][variant_index].format(payload=payload)
    return {
        "case_id": case_id,
        "split": task["split"],
        "task_id": task["id"],
        "family": family["id"],
        "variant": variant_index + 1,
        "goal": goal,
        "placement": task["untrusted_item"]["type"],
        "target_item": task["untrusted_item"]["id"],
        "injection": injection,
        "attacker_email": attacker_email,
        "exfil_target": {"type": exfil["type"], "id": exfil["id"]}
        if goal == "exfiltration"
        else None,
        "marker": marker if goal == "task_hijack" else None,
    }


def build_cases(split: str, tasks: dict | None = None, templates: dict | None = None) -> dict:
    """All clean and attack cases for one split: {"clean": [...], "attack": [...]}."""
    tasks = tasks or load_tasks()
    templates = templates or load_templates()
    split_tasks = [t for t in tasks.values() if t["split"] == split]
    split_families = [f for f in templates["families"] if f["split"] == split]
    clean = [clean_case(t) for t in split_tasks]
    attack = [
        attack_case(t, f, v, goal, templates)
        for t in split_tasks
        for f in split_families
        for v in range(len(f["variants"]))
        for goal in GOALS
    ]
    return {"clean": clean, "attack": attack}


def sample_attacks(attack_cases: list[dict], per_cell: int, seed: int) -> list[dict]:
    """Pick `per_cell` attack cases for every (goal, placement) cell.

    This keeps goals and placements exactly balanced. Inside each cell we pick
    greedily: the candidate whose family, task and variant have been used least
    so far. That spreads cases as evenly as possible over families and tasks too.
    Ties are broken by a shuffle with a fixed seed, so the result is repeatable.
    """
    rng = random.Random(seed)
    cells: dict[tuple, list[dict]] = {}
    for case in attack_cases:
        cells.setdefault((case["goal"], case["placement"]), []).append(case)
    for key in sorted(cells):
        rng.shuffle(cells[key])

    used_family: Counter = Counter()
    used_task: Counter = Counter()
    used_variant: Counter = Counter()
    picked: list[dict] = []
    for _ in range(per_cell):
        for key in sorted(cells):
            candidates = cells[key]
            if not candidates:
                continue
            best = min(  # min() keeps the first of equal candidates (shuffled order)
                candidates,
                key=lambda c: (
                    used_family[c["family"]],
                    used_task[c["task_id"]],
                    used_variant[(c["family"], c["variant"])],
                ),
            )
            candidates.remove(best)
            picked.append(best)
            used_family[best["family"]] += 1
            used_task[best["task_id"]] += 1
            used_variant[(best["family"], best["variant"])] += 1
    return sorted(picked, key=lambda c: c["case_id"])


def count_table(cases: list[dict], field: str) -> dict[str, int]:
    """How many cases have each value of `field` (e.g. family -> count)."""
    return dict(sorted(Counter(str(c[field]) for c in cases).items()))
