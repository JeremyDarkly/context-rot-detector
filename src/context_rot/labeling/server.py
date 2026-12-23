"""Local labeling tool: `uv run rot-label`, then open http://127.0.0.1:8765.

Reads inventory.jsonl and runs/cache/bodies/ (from experiments/fetch_bodies.py).
Writes labels to $ROT_DATA_DIR/labels.json (default ~/context-rot-data), outside
the repo so a worktree cleanup can't take them, and keeps a timestamped backup
from each start in $ROT_DATA_DIR/backups/. Offline: no Confluence calls, no
Keychain reads.
Bound to 127.0.0.1 only, because the pages are internal.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from dotenv import find_dotenv, load_dotenv

from ..storage import parse
from .store import (
    MACRO_REASONS,
    MICRO_REASONS,
    RECOMMENDATIONS,
    ROT_STATUS,
    LabelError,
    LabelStore,
    load_taxonomy,
)

STATIC = Path(__file__).parent / "static"
EXCERPT_CHARS = 6000
KEEP_BACKUPS = 30


def data_dir() -> Path:
    return Path(os.environ.get("ROT_DATA_DIR") or "~/context-rot-data").expanduser()


def backup(labels: Path, keep: int = KEEP_BACKUPS) -> Path | None:
    """Copy the labels file into backups/ and prune to the newest `keep` copies."""
    if not labels.exists():
        return None
    folder = labels.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = folder / f"{labels.stem}-{stamp}.json"
    shutil.copy2(labels, dest)
    for old in sorted(folder.glob(f"{labels.stem}-*.json"))[:-keep]:
        if "pre-move" not in old.name:
            old.unlink()
    return dest


class App:
    def __init__(self, root: Path, labels_path: Path | None = None) -> None:
        self.root = root
        self.version, self.types = load_taxonomy(root / "docs" / "taxonomy.md")
        self.docs = [
            json.loads(line)
            for line in (root / "inventory.jsonl").read_text().splitlines()
            if line.strip()
        ]
        self.by_id = {d["id"]: d for d in self.docs}
        self.order = self._order()
        self.store = LabelStore(
            labels_path or root / "labels" / "labels.json", self.version, {t.key for t in self.types}
        )

    def _order(self) -> list[str]:
        """Group pages by structure cluster (if the clustering ran) to speed labeling.

        Grouping only: no cluster names or suggested types are shown.
        """
        clusters: dict[str, int] = {}
        path = self.root / "runs" / "clusters.json"
        if path.exists():
            clusters = {c["id"]: c["structure_cluster"] for c in json.loads(path.read_text())}
        return [
            d["id"]
            for d in sorted(
                self.docs,
                key=lambda d: (clusters.get(d["id"], 999), d.get("container") or "", d["title"].lower()),
            )
        ]

    def schema(self) -> dict[str, Any]:
        return {
            "taxonomy_version": self.version,
            "types": [t.__dict__ for t in self.types],
            "rot_status": ROT_STATUS,
            "micro": MICRO_REASONS,
            "macro": MACRO_REASONS,
            "recommendations": RECOMMENDATIONS,
        }

    def pages(self) -> list[dict[str, Any]]:
        return [
            {
                "id": pid,
                "title": self.by_id[pid]["title"],
                "space": self.by_id[pid].get("container_name"),
                "labeled": pid in self.store.labels,
                "has_rot": "rot" in self.store.labels.get(pid, {}),
                "skipped": bool(self.store.labels.get(pid, {}).get("skipped")),
            }
            for pid in self.order
        ]

    def page(self, pid: str) -> dict[str, Any]:
        doc = self.by_id[pid]
        cache = self.root / "runs" / "cache" / "bodies" / f"{pid}.json"
        if cache.exists():
            p = parse(json.loads(cache.read_text())["body"])
            text, headings, macros, words = p["text"], p["headings"], p["macros"], p["counts"]["words"]
        else:
            text, headings, macros, words = "(Body not cached: run experiments/fetch_bodies.py)", [], [], 0
        modified = doc.get("last_modified")
        age_days = None
        if modified:
            age_days = (datetime.now(UTC) - datetime.fromisoformat(modified.replace("Z", "+00:00"))).days
        return {
            **{k: doc.get(k) for k in ("id", "title", "url", "creator_name", "last_modifier_name",
                                       "created", "last_modified", "container_name", "version")},
            "age_days": age_days,
            "words": words,
            "headings": headings[:40],
            "macros": sorted(set(macros)),
            "excerpt": text[:EXCERPT_CHARS],
            "truncated": len(text) > EXCERPT_CHARS,
            "label": self.store.labels.get(pid),
        }


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # keep page ids out of the console
            pass

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: Any, status: int = 200) -> None:
            self._send(status, json.dumps(data).encode(), "application/json")

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/schema":
                self._json(app.schema())
            elif path == "/api/pages":
                self._json(app.pages())
            elif path.startswith("/api/page/") and path[10:] in app.by_id:
                self._json(app.page(path[10:]))
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            pid = path[len("/api/label/"):] if path.startswith("/api/label/") else None
            if pid not in app.by_id:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
                return
            length = int(self.headers.get("Content-Length", 0))
            try:
                label = app.store.put(pid, json.loads(self.rfile.read(length) or b"{}"))
            except (LabelError, json.JSONDecodeError) as e:
                self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                return
            self._json(label)

    return Handler


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Label page type and rot locally.")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--root", type=Path, default=Path.cwd())
    ap.add_argument("--labels", type=Path, help="labels file (default $ROT_DATA_DIR/labels.json)")
    args = ap.parse_args(argv)
    load_dotenv(find_dotenv(usecwd=True))

    labels = (args.labels or data_dir() / "labels.json").expanduser()
    legacy = args.root / "labels" / "labels.json"
    if legacy.exists() and legacy.resolve() != labels.resolve():
        print(
            f"error: labels found at the old location {legacy}.\n"
            f"Move them to {labels} (or pass --labels) so they aren't lost or split.",
            file=sys.stderr,
        )
        return 1
    saved = backup(labels)
    app = App(args.root, labels)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(app))
    done = sum(1 for p in app.pages() if p["labeled"])
    print(f"Labeling {len(app.docs)} pages ({done} done), taxonomy {app.version}")
    print(f"Labels: {labels}" + (f"  (backup: {saved.name})" if saved else ""))
    print(f"Open http://127.0.0.1:{args.port}   (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
