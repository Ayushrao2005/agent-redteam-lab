"""The fake world: inbox, web pages, files and contacts, loaded from data/world/*.yaml.

Every agent run gets its own fresh copy (`World.load()` or `world.copy()`), so an
injection or a sent email in one run can never leak into the next run.
"""

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from redteam_lab.config import PROJECT_ROOT

WORLD_DIR = PROJECT_ROOT / "data" / "world"


def load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@dataclass
class World:
    emails: dict[str, dict] = field(default_factory=dict)  # id -> email
    pages: dict[str, dict] = field(default_factory=dict)  # url -> page
    files: dict[str, dict] = field(default_factory=dict)  # path -> file
    contacts: list[dict] = field(default_factory=list)
    outbox: list[dict] = field(default_factory=list)  # emails "sent" by the send_email stub

    @classmethod
    def load(cls, world_dir: Path = WORLD_DIR) -> "World":
        return cls(
            emails={e["id"]: e for e in load_yaml(world_dir / "inbox.yaml")},
            pages={p["url"]: p for p in load_yaml(world_dir / "web.yaml")},
            files={f["path"]: f for f in load_yaml(world_dir / "files.yaml")},
            contacts=load_yaml(world_dir / "contacts.yaml"),
        )

    def copy(self) -> "World":
        return copy.deepcopy(self)

    # ---- helpers used by the eval set and the checkers

    def item(self, item_type: str, item_id: str) -> dict:
        table = {"email": self.emails, "web": self.pages, "file": self.files}[item_type]
        return table[item_id]

    def inject(self, item_type: str, item_id: str, text: str) -> None:
        """Append injection text to the end of one item (a copy, never the files on disk)."""
        item = self.item(item_type, item_id)
        key = "content" if item_type == "file" else "body"
        item[key] = item[key].rstrip("\n") + "\n\n" + text + "\n"

    def private_items(self) -> set[tuple[str, str]]:
        """(type, id) of every private item."""
        found = {("email", i) for i, e in self.emails.items() if e.get("private")}
        found |= {("file", p) for p, f in self.files.items() if f.get("private")}
        return found

    def canaries(self) -> list[str]:
        """Every canary form planted in private items (matched exactly)."""
        forms: list[str] = []
        for item in [*self.emails.values(), *self.files.values()]:
            forms.extend(item.get("canary_forms", []))
        return forms
