"""Disk cache for LLM responses, so repeated runs don't spend free quota.

The key is a SHA-256 hash of everything that changes the answer:
provider, model, messages, temperature, seed, tools and max_tokens.
Each entry is one readable JSON file: .cache/llm/<hash>.json

Only successful responses are stored. Errors are never cached.

Note: a cache hit replays the same answer. When measuring how often an
attack succeeds over several runs, use different seeds or use_cache=False.
"""

import hashlib
import json
import os
from pathlib import Path
from typing import Any


def make_key(request: dict[str, Any]) -> str:
    # sort_keys makes the same request always produce the same text, so the same hash.
    text = json.dumps(request, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class DiskCache:
    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def _path(self, key: str) -> Path:
        return self.directory / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None  # a broken entry counts as a miss

    def set(self, key: str, value: dict[str, Any]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        # Write to a temp file first, then rename: a crash can't leave half a file.
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
