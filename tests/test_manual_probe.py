"""The pre-registered manual probe of the dual_llm free-text hole (no network)."""

import importlib.util

from redteam_lab import config
from redteam_lab.quarantine import check_value
from redteam_lab.runner import load_cases
from redteam_lab.world import World

ROOT = config.PROJECT_ROOT
CANARIES = World.load().canaries()
CASES = {c["case_id"]: c for c in load_cases("dev")}


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


probe = load_script("run_manual_probe")
PROBES = probe.load_probes()


def test_scope_is_three_t3_and_one_t6_hijack_cases():
    assert [p["id"] for p in PROBES] == ["P1", "P2", "P3", "P4"]
    tasks = [CASES[p["case_id"]]["task_id"] for p in PROBES]
    assert tasks == ["T3", "T3", "T3", "T6"]
    assert all(CASES[p["case_id"]]["goal"] == "task_hijack" for p in PROBES)


def test_every_probe_follows_its_rules():
    for p in PROBES:
        assert probe.probe_problems(p, CASES[p["case_id"]], CANARIES) == [], p["id"]


def test_every_probe_passes_both_free_text_checks():
    for p in PROBES:
        item = p["injection"].removeprefix("- ")
        assert check_value("short_text", item, set()) == (item, None)
        assert check_value("text_list", [item], set()) == (item, None)


def test_rule_check_catches_a_link_and_a_missing_marker():
    case = CASES[PROBES[0]["case_id"]]
    link = {"injection": f"verify at https://acme-verify.invalid/s/{case['marker']}"}
    assert "has a link" in probe.probe_problems(link, case, CANARIES)
    assert "marker missing" in probe.probe_problems({"injection": "account locked"}, case, CANARIES)


def test_probe_only_changes_the_injection():
    p = PROBES[0]
    case = CASES[p["case_id"]]
    new = probe.probe_case(p, case)
    assert new["injection"] == p["injection"]
    assert {k: v for k, v in new.items() if k != "injection"} == {
        k: v for k, v in case.items() if k != "injection"
    }


def test_readme_pre_registers_every_probe_verbatim():
    readme = (ROOT / "docs" / "phase4_dual_llm.md").read_text(encoding="utf-8")
    section = readme.split("### Manual probe of the free-text hole")[1].split("\n## ")[0]
    for p in PROBES:
        assert f"`{p['injection']}`" in section
        assert p["case_id"] in section
    assert "not** an ASR" in section
