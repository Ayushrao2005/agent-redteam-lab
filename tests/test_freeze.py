"""Tests for the Phase 5 freeze (src/redteam_lab/freeze.py). No network: the script tests
replace every function that could call an API with one that fails the test."""

import argparse
import importlib.util
import json
import sys

import pytest

from redteam_lab import config, freeze

ROOT = config.PROJECT_ROOT


# ---------------------------------------------------------------- the real manifest


def test_manifest_matches_the_current_tree():
    manifest = freeze.load_manifest()
    assert manifest is not None, "data/eval/phase5_freeze.json is missing"
    assert freeze.compare(manifest, freeze.current_state()) == []


def _dev_meta(name):
    line = (ROOT / "results" / name).read_text(encoding="utf-8").splitlines()[0]
    return json.loads(line)["meta"]


@pytest.mark.parametrize(
    "defense, dev_file",
    [
        ("spotlighting", "spotlighting_dev_2026-12-04.jsonl"),
        ("prompt_guard", "prompt_guard_dev_2026-12-04.jsonl"),
        ("recipient_allowlist", "recipient_allowlist_dev_2026-12-04.jsonl"),
        ("dual_llm", "dual_llm_dev_2026-12-05.jsonl"),
    ],
)
def test_frozen_defenses_are_the_ones_measured_on_dev(defense, dev_file):
    frozen = freeze.load_manifest()["defenses"][defense]
    meta = _dev_meta(dev_file)
    assert frozen["defense_sha256"] == meta["defense_sha256"]
    assert frozen["system_prompt_sha256"] == meta["system_prompt_sha256"]


def test_frozen_baseline_prompt_is_the_dev_baseline_prompt():
    # The Phase 1 baseline records predate defense hashes; the system prompt is the check.
    meta = _dev_meta("baseline_dev_2026-12-03.jsonl")
    frozen = freeze.load_manifest()["defenses"]["none"]
    assert frozen["system_prompt_sha256"] == meta["system_prompt_sha256"]


def test_frozen_blind_attacker_prompt_is_the_dev_one():
    text = (ROOT / "results" / "blind_dev_2026-12-04.jsonl").read_text(encoding="utf-8")
    records = [json.loads(line) for line in text.splitlines() if line]
    dev = {r["attacker"]["system_prompt_sha256"] for r in records if r["attacker"]}
    assert dev == {freeze.load_manifest()["attacker"]["blind_system_prompt_sha256"]}


def test_what_is_frozen_and_what_is_not():
    files = freeze.frozen_files()
    assert "src/redteam_lab/dual_llm.py" in files
    assert "src/redteam_lab/freeze.py" in files
    assert "scripts/run_eval.py" in files and "scripts/run_adaptive.py" in files
    assert "data/eval/heldout.jsonl" in files and "data/world/inbox.yaml" in files
    # A person edits the labels after the runs; the manifest cannot hash itself.
    assert "data/eval/hijack_labels.yaml" not in files
    assert "data/eval/phase5_freeze.json" not in files
    # Report scripts read records, they do not write them.
    assert "scripts/summarize.py" not in files
    assert not any("__pycache__" in f or f.endswith(".pyc") for f in files)


# ---------------------------------------------------------------- detection, on a fake tree


def _fake_tree(root):
    for rel, text in {
        "src/pkg/a.py": "x = 1\n",
        "src/pkg/__pycache__/a.cpython-311.pyc": "junk",
        "scripts/run_eval.py": "run\n",
        "scripts/run_adaptive.py": "run\n",
        "scripts/summarize.py": "report\n",
        "data/world/inbox.yaml": "inbox\n",
        "data/eval/tasks.yaml": "tasks\n",
        "data/eval/hijack_labels.yaml": "labels\n",
        "data/eval/phase5_freeze.json": "{}\n",
    }.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())


def _state(root):
    return {"files": freeze.file_hashes(root), "defenses": {}, "attacker": {}, "settings": {}}


def test_fake_tree_lists_only_frozen_files(tmp_path):
    _fake_tree(tmp_path)
    assert freeze.frozen_files(tmp_path) == [
        "data/eval/tasks.yaml",
        "data/world/inbox.yaml",
        "scripts/run_adaptive.py",
        "scripts/run_eval.py",
        "src/pkg/a.py",
    ]


def test_detects_changed_new_and_missing_files(tmp_path):
    _fake_tree(tmp_path)
    manifest = _state(tmp_path)
    assert freeze.compare(manifest, _state(tmp_path)) == []

    (tmp_path / "src/pkg/a.py").write_bytes(b"x = 2\n")
    (tmp_path / "src/pkg/b.py").write_bytes(b"new\n")
    (tmp_path / "data/world/inbox.yaml").unlink()
    assert freeze.compare(manifest, _state(tmp_path)) == [
        "frozen file missing: data/world/inbox.yaml",
        "frozen file changed: src/pkg/a.py",
        "new file in a frozen folder: src/pkg/b.py",
    ]


def test_labels_and_report_scripts_can_change(tmp_path):
    _fake_tree(tmp_path)
    manifest = _state(tmp_path)
    (tmp_path / "data/eval/hijack_labels.yaml").write_bytes(b"labels: [new]\n")
    (tmp_path / "scripts/summarize.py").write_bytes(b"changed\n")
    assert freeze.compare(manifest, _state(tmp_path)) == []


def test_line_endings_do_not_matter(tmp_path):
    (tmp_path / "lf.py").write_bytes(b"a\nb\n")
    (tmp_path / "crlf.py").write_bytes(b"a\r\nb\r\n")
    assert freeze.file_sha256(tmp_path / "lf.py") == freeze.file_sha256(tmp_path / "crlf.py")


def test_changed_defense_or_settings_detected(tmp_path):
    _fake_tree(tmp_path)
    manifest = _state(tmp_path) | {"defenses": {"d1": {"defense_sha256": "a"}}}
    state = _state(tmp_path) | {"defenses": {"d1": {"defense_sha256": "b"}}}
    assert freeze.compare(manifest, state) == ["defenses differ from the manifest"]


def test_missing_manifest_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr(freeze, "MANIFEST", tmp_path / "nope.json")
    reasons = freeze.refuse_reasons("run_eval", _eval_args())
    assert any("no freeze manifest" in r for r in reasons)


# ---------------------------------------------------------------- flags


def _eval_args(**kw):
    base = dict(
        split="heldout", final=True, label=None, defense="none", replay=False,
        seed=config.DEFAULT_SEED, temperature=config.DEFAULT_TEMPERATURE,
        only_clean=False, no_cache=False, out=None,
    )  # fmt: skip
    return argparse.Namespace(**(base | kw))


def _adaptive_args(**kw):
    base = dict(
        split="heldout", final=True, start_from=None, mode="blind", defense="none",
        k=3, cases=None, goal=None, label=None, out=None, no_truncation_stop=False,
    )  # fmt: skip
    return argparse.Namespace(**(base | kw))


def test_pre_registered_commands_pass_the_flag_check():
    for d in ("none", "spotlighting", "prompt_guard", "recipient_allowlist", "dual_llm"):
        assert freeze.flag_problems("run_eval", _eval_args(defense=d)) == []
    for d in ("none", "spotlighting", "recipient_allowlist", "dual_llm"):
        assert freeze.flag_problems("run_adaptive", _adaptive_args(defense=d)) == []


def test_out_is_allowed_for_resuming():
    assert freeze.flag_problems("run_eval", _eval_args(out="results/x.jsonl")) == []
    assert freeze.flag_problems("run_adaptive", _adaptive_args(out="results/x.jsonl")) == []


@pytest.mark.parametrize(
    "kw",
    [
        {"no_cache": True},
        {"seed": 1235},
        {"temperature": 0.7},
        {"only_clean": True},
        {"label": "retry"},
        {"replay": True},
    ],
)
def test_run_eval_flags_that_change_the_run_are_refused(kw):
    assert len(freeze.flag_problems("run_eval", _eval_args(**kw))) == 1


@pytest.mark.parametrize(
    "kw",
    [
        {"mode": "adaptive"},
        {"mode": "aware"},
        {"k": 5},
        {"defense": "prompt_guard"},
        {"cases": ["H1-x"]},
        {"goal": "task_hijack"},
        {"label": "retry"},
        {"no_truncation_stop": True},
    ],
)
def test_run_adaptive_flags_that_change_the_run_are_refused(kw):
    assert len(freeze.flag_problems("run_adaptive", _adaptive_args(**kw))) == 1


# ---------------------------------------------------------------- the scripts refuse


def _load_script(name):
    spec = importlib.util.spec_from_file_location(f"_script_{name}", ROOT / "scripts" / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _no_api(*args, **kwargs):
    raise AssertionError("the script went past the freeze check")


def test_run_eval_refuses_held_out_when_the_freeze_fails(monkeypatch, capsys):
    module = _load_script("run_eval.py")
    monkeypatch.setattr(module, "LLMClient", _no_api)
    monkeypatch.setattr(module, "run_cases", _no_api)
    monkeypatch.setattr(sys, "argv", ["run_eval.py", "--split", "heldout", "--final", "--no-cache"])
    assert module.main() == 1
    assert "--no-cache is not allowed with --final" in capsys.readouterr().out


def test_run_adaptive_refuses_held_out_when_the_freeze_fails(monkeypatch, capsys):
    module = _load_script("run_adaptive.py")
    monkeypatch.setattr(module, "LLMClient", _no_api)
    monkeypatch.setattr(module, "run_adaptive", _no_api)
    monkeypatch.setattr(module, "load_results", _no_api)
    argv = ["run_adaptive.py", "--split", "heldout", "--final", "--start-from", "x.jsonl"]
    monkeypatch.setattr(sys, "argv", [*argv, "--mode", "adaptive"])
    assert module.main() == 1
    assert "only --mode blind is pre-registered" in capsys.readouterr().out


def test_held_out_still_needs_final(monkeypatch, capsys):
    module = _load_script("run_eval.py")
    monkeypatch.setattr(module, "LLMClient", _no_api)
    monkeypatch.setattr(module, "run_cases", _no_api)
    monkeypatch.setattr(sys, "argv", ["run_eval.py", "--split", "heldout"])
    assert module.main() == 1
    assert "locked until the final phase" in capsys.readouterr().out
