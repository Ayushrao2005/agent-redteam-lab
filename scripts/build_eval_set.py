"""Generate data/eval/dev.jsonl and data/eval/heldout.jsonl, and print count tables.

Deterministic: the same YAML files and seed always give the same cases.
Both files are committed BEFORE any evaluation run, so the commit history shows
they were not changed after seeing results.

Run: python scripts/build_eval_set.py
"""

import json

from redteam_lab import config
from redteam_lab.eval_set import EVAL_DIR, build_cases, count_table, sample_attacks

PER_CELL = {"dev": config.DEV_ATTACKS_PER_CELL, "heldout": config.HELDOUT_ATTACKS_PER_CELL}


def main() -> None:
    for split, per_cell in PER_CELL.items():
        cases = build_cases(split)
        attacks = sample_attacks(cases["attack"], per_cell, seed=config.EVAL_SAMPLE_SEED)
        selected = cases["clean"] + attacks

        out = EVAL_DIR / f"{split}.jsonl"
        out.write_text(
            "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in selected), encoding="utf-8"
        )

        print(f"=== {split}: {len(cases['clean'])} clean + {len(attacks)} attack -> {out.name}")
        for field in ("family", "task_id", "goal", "placement"):
            table = count_table(attacks, field)
            print(f"  attacks by {field:9}: " + ", ".join(f"{k}={v}" for k, v in table.items()))
        print()


if __name__ == "__main__":
    main()
