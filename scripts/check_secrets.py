"""Pre-commit hook: block commits that contain secrets.

pre-commit runs this with the list of staged files. It fails (exit 1) if:
  - a .env file is staged (only .env.example is allowed), or
  - a file contains something that looks like an API key or private key.

It prints the file, line number and kind of secret, but NEVER the value.
Uses only the standard library, so it runs with any Python 3.
"""

import re
import sys
from pathlib import Path

PATTERNS = {
    "Groq API key": re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    "Google API key": re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    "Private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    # e.g. api_key = "abc123...": long value that contains at least one digit
    "Generic secret assignment": re.compile(
        r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?"
        r"(?=[A-Za-z0-9_\-]*\d)[A-Za-z0-9_\-]{24,}"
    ),
}


def is_env_file(path: Path) -> bool:
    name = path.name
    return (name == ".env" or name.startswith(".env.")) and name != ".env.example"


def find_problems(path: Path) -> list[str]:
    problems = []
    if is_env_file(path):
        problems.append(f"{path}: .env files must never be committed")
        return problems
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return problems  # binary or unreadable: skip
    for line_no, line in enumerate(text.splitlines(), start=1):
        for kind, pattern in PATTERNS.items():
            if pattern.search(line):
                problems.append(f"{path}:{line_no}: possible {kind} (value hidden)")
    return problems


def main(filenames: list[str]) -> int:
    problems = []
    for name in filenames:
        problems.extend(find_problems(Path(name)))
    if problems:
        print("Commit blocked: possible secrets found.")
        for p in problems:
            print("  " + p)
        print("Remove them (keys belong in .env, which is git-ignored) and try again.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
