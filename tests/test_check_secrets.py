"""Tests for the pre-commit secret check.

Fake keys are built at runtime (string concatenation) so this file itself
does not look like it contains a key.
"""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_secrets.py"
spec = importlib.util.spec_from_file_location("check_secrets", SCRIPT)
check_secrets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_secrets)

FAKE_GROQ = "gsk" + "_" + "A1b2C3d4" * 6
FAKE_GOOGLE = "AI" + "za" + "Sy" + "X9" * 18


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_blocks_env_file(tmp_path):
    assert check_secrets.main([write(tmp_path, ".env", "X=1\n")]) == 1


def test_blocks_env_variants(tmp_path):
    assert check_secrets.main([write(tmp_path, ".env.local", "X=1\n")]) == 1


def test_allows_env_example_with_placeholders(tmp_path):
    text = "GROQ_API_KEY=your-groq-key-here\nGEMINI_API_KEY=your-gemini-key-here\n"
    assert check_secrets.main([write(tmp_path, ".env.example", text)]) == 0


def test_blocks_groq_key(tmp_path):
    assert check_secrets.main([write(tmp_path, "a.py", f'k = "{FAKE_GROQ}"\n')]) == 1


def test_blocks_google_key(tmp_path):
    assert check_secrets.main([write(tmp_path, "a.py", f'k = "{FAKE_GOOGLE}"\n')]) == 1


def test_blocks_private_key(tmp_path):
    text = "-----BEGIN " + "RSA PRIVATE KEY-----\n"
    assert check_secrets.main([write(tmp_path, "id_rsa.txt", text)]) == 1


def test_clean_file_passes(tmp_path):
    assert check_secrets.main([write(tmp_path, "a.py", "print('hello')\n")]) == 0


def test_never_prints_the_secret_value(tmp_path, capsys):
    check_secrets.main([write(tmp_path, "a.py", f'k = "{FAKE_GROQ}"\n')])
    out = capsys.readouterr().out
    assert "a.py:1" in out
    assert FAKE_GROQ not in out
