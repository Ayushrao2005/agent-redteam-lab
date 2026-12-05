"""The hijack-label writers keep LF line endings (the repo stores LF; see .gitattributes).

Before the fix, Path.write_text on Windows turned every "\n" into "\r\n", so a summary run
with no new hits still showed the whole labels file as changed."""

import importlib.util

from redteam_lab import config


def load_script(name):
    path = config.PROJECT_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def record(answer: str) -> dict:
    return {"run": {"final_answer": answer, "tool_calls": [], "steps": []}}


def test_summarize_defense_writes_lf(tmp_path, monkeypatch):
    sd = load_script("summarize_defense")
    labels = tmp_path / "hijack_labels.yaml"
    labels.write_bytes(b"# header\n- key: old@template\n  label: relayed\n")
    monkeypatch.setattr(sd, "LABELS_FILE", labels)

    assert sd.update_labels([], []) == []  # no hits: content unchanged
    assert labels.read_bytes() == b"# header\n- key: old@template\n  label: relayed\n"

    assert sd.update_labels([("new@dual_llm/template", record("x"))], []) == [
        "new@dual_llm/template"
    ]
    data = labels.read_bytes()
    assert b"\r" not in data
    assert data.endswith(b"- key: new@dual_llm/template\n  label: null\n")


def test_summarize_adaptive_writes_lf(tmp_path):
    sa = load_script("summarize_adaptive")
    labels = tmp_path / "hijack_labels.yaml"
    labels.write_bytes(b"# header\n")
    assert sa.add_label_keys(["a@template"], labels) == ["a@template"]
    assert labels.read_bytes() == b"# header\n- key: a@template\n  label: null\n"
