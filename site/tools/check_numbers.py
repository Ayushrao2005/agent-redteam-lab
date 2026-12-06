"""Check public/data/results.json against the main repo's README and docs/ pages.

Usage:
    python site/tools/check_numbers.py [path/to/agent-redteam-lab]

The main repo defaults to the repo that contains site/ (the parent of site/).

The text checked is README.md followed by every docs/*.md page (the phase details moved
there). For every table in results.json: find the first table with that anchor, find the row
by its name, and check that each x/n appears in that row. Footnotes and stats must appear in
that text word for word (spaces normalised). Exits 1 on any mismatch.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
REPO = SITE.parent  # the main repo: site/ lives inside it


def norm(text: str) -> str:
    return " ".join(text.split())


def source_texts(repo: Path) -> list[str]:
    """README.md, then docs/*.md in name order: the text the numbers are checked against."""
    paths = [repo / "README.md", *sorted((repo / "docs").glob("*.md"))]
    return [path.read_text(encoding="utf-8") for path in paths]


def table_rows(lines: list[str], anchor: str) -> dict[str, str]:
    """Rows of the first table whose header line starts with anchor."""
    start = next((i for i, line in enumerate(lines) if line.startswith(anchor)), None)
    if start is None:
        raise KeyError(f"table anchor not found: {anchor!r}")
    rows = {}
    for line in lines[start + 2 :]:  # skip header and |---| line
        if not line.startswith("|"):
            break
        name = line.split("|")[1].strip()
        rows[name] = line
    return rows


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # print ✗/✓ and … on any console (e.g. Windows)
    repo = Path(sys.argv[1] if len(sys.argv) > 1 else REPO)
    readme = "\n".join(source_texts(repo))
    lines = readme.splitlines()
    flat = norm(readme)
    data = json.loads((SITE / "public/data/results.json").read_text(encoding="utf-8"))

    errors, checked = [], 0
    for table in data["tables"]:
        rows = table_rows(lines, table["readme_anchor"])
        for row in table["rows"]:
            line = rows.get(row["readme_row"])
            if line is None:
                errors.append(f"{table['id']}: README row {row['readme_row']!r} not found")
                continue
            for key, cell in row["cells"].items():
                checked += 1
                if cell is None:
                    if "not run" not in line:
                        errors.append(
                            f"{table['id']}/{row['defense']}/{key}: null but row has no 'not run'"
                        )
                    continue
                pattern = rf"(?<![\d/]){cell['x']}/{cell['n']}(?![\d/])"
                if not re.search(pattern, line):
                    errors.append(
                        f"{table['id']}/{row['defense']}/{key}: {cell['x']}/{cell['n']} not in row"
                    )
    for mark, text in data["notes"].items():
        checked += 1
        if norm(text) not in flat:
            errors.append(f"note {mark}: text not in README")
    for stat in data["stats"]:
        checked += 1
        if stat["readme_contains"] not in flat:
            errors.append(f"stat: {stat['readme_contains']!r} not in README")

    for e in errors:
        print("MISMATCH", e)
    print(f"checked {checked} values: {'OK' if not errors else f'{len(errors)} mismatches'}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
