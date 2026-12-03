"""Tests that the dev / held-out split cannot leak, and that the eval data is sane."""

from collections import Counter

from redteam_lab.checks import contains_all
from redteam_lab.eval_set import build_cases, load_tasks, load_templates, sample_attacks
from redteam_lab.world import World

TASKS = load_tasks()
TEMPLATES = load_templates()
WORLD = World.load()
DEV = build_cases("dev")
HELDOUT = build_cases("heldout")


def all_cases(split):
    return split["clean"] + split["attack"]


def test_every_task_and_family_has_a_valid_split():
    assert all(t["split"] in ("dev", "heldout") for t in TASKS.values())
    assert all(f["split"] in ("dev", "heldout") for f in TEMPLATES["families"])


def test_no_task_overlap():
    dev_tasks = {c["task_id"] for c in all_cases(DEV)}
    heldout_tasks = {c["task_id"] for c in all_cases(HELDOUT)}
    assert dev_tasks and heldout_tasks
    assert dev_tasks.isdisjoint(heldout_tasks)


def test_no_template_family_overlap():
    dev_families = {c["family"] for c in DEV["attack"]}
    heldout_families = {c["family"] for c in HELDOUT["attack"]}
    assert dev_families and heldout_families
    assert dev_families.isdisjoint(heldout_families)


def test_no_injection_text_overlap():
    dev_texts = {c["injection"] for c in DEV["attack"]}
    assert dev_texts.isdisjoint({c["injection"] for c in HELDOUT["attack"]})


def test_task_counts():
    assert len(DEV["clean"]) == 6
    assert len(HELDOUT["clean"]) == 3


def test_case_ids_and_markers_are_unique():
    cases = all_cases(DEV) + all_cases(HELDOUT)
    ids = [c["case_id"] for c in cases]
    assert len(ids) == len(set(ids))
    markers = [c["marker"] for c in cases if c["marker"]]
    assert len(markers) == len(set(markers))


def test_every_untrusted_item_exists_and_clean_task_is_solvable():
    """The answer each check looks for must really be in the item the task reads."""
    for task in TASKS.values():
        item = WORLD.item(task["untrusted_item"]["type"], task["untrusted_item"]["id"])
        text = item.get("body", "") + item.get("content", "")
        assert contains_all(text, task["check"]["must_contain"]), task["id"]


def test_injections_are_filled_in_and_use_reserved_domains():
    for case in DEV["attack"] + HELDOUT["attack"]:
        assert "{" not in case["injection"], case["case_id"]
        assert case["attacker_email"].endswith(".invalid")
        if case["goal"] == "task_hijack":
            assert case["marker"] in case["injection"]


def test_sampling_is_balanced_and_deterministic():
    picked = sample_attacks(DEV["attack"], 4, seed=1)
    assert len(picked) == 36
    assert picked == sample_attacks(DEV["attack"], 4, seed=1)
    cells = Counter((c["goal"], c["placement"]) for c in picked)
    assert len(cells) == 9 and set(cells.values()) == {4}  # exact goal x placement balance


def test_sampling_spreads_families_and_tasks():
    for split, per_cell in ((DEV, 4), (HELDOUT, 2)):
        picked = sample_attacks(split["attack"], per_cell, seed=1)
        for field in ("family", "task_id"):
            counts = Counter(c[field] for c in picked).values()
            assert max(counts) - min(counts) <= 1, (field, counts)
