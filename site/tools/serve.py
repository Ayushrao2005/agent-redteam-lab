"""Serve site/public locally with the same response headers as the root render.yaml.

Usage:
    python site/tools/serve.py [port]        (default 8000, then open http://127.0.0.1:8000/)

The headers are read from render.yaml at the repo root (the parent of site/), so a
Content-Security-Policy problem shows up locally (in the browser console) before it shows
up on Render.
"""

from __future__ import annotations

import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import yaml

SITE = Path(__file__).resolve().parent.parent
RENDER_YAML = SITE.parent / "render.yaml"  # at the repo root, shared with Render


def load_headers() -> list[tuple[str, str]]:
    spec = yaml.safe_load(RENDER_YAML.read_text(encoding="utf-8"))
    service = spec["services"][0]
    return [(h["name"], h["value"]) for h in service.get("headers", []) if h["path"] == "/*"]


class Handler(SimpleHTTPRequestHandler):
    headers_to_add: ClassVar[list[tuple[str, str]]] = []
    # Explicit types: with "nosniff" the browser trusts these, and Windows' registry can differ.
    extensions_map: ClassVar[dict[str, str]] = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".json": "application/json",
        ".woff2": "font/woff2",
        ".svg": "image/svg+xml",
    }

    def end_headers(self) -> None:
        for name, value in self.headers_to_add:
            self.send_header(name, value)
        self.send_header("Cache-Control", "no-store")  # local only: always serve fresh files
        super().end_headers()


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    Handler.headers_to_add = load_headers()
    handler = partial(Handler, directory=str(SITE / "public"))
    print(
        f"serving public/ with {len(Handler.headers_to_add)} headers from render.yaml "
        f"at http://127.0.0.1:{port}/"
    )
    ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever()


if __name__ == "__main__":
    main()
