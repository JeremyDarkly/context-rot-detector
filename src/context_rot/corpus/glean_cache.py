"""Evidence from other company sources (Slack, Jira, Gong, Drive, the public docs ...) found through Glean.

Until the bot can call Glean itself (issue #10), the searches run in a Claude
session through the approved Glean connector and are saved here, one file per
page, outside the repo:

    $ROT_DATA_DIR/evidence/glean/<page id>.json   (default ~/context-rot-data)

    {"page_id": "...", "fetched_at": "<iso>", "queries": [{"query": "...", "after": "YYYY-MM-DD"}],
     "hits": [{"source": "slack", "title": "...", "url": "...", "date": "YYYY-MM-DD", "excerpt": "..."}]}

`rot-run --glean-cache` adds the hits to the purpose check's candidates. A
missing file means no Glean evidence for that page, not an error.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

EXCERPT_CHARS = 400
MAX_HITS = 8


def cache_dir() -> Path:
    return Path(os.environ.get("ROT_DATA_DIR", Path.home() / "context-rot-data")) / "evidence" / "glean"


def candidates(doc: Mapping[str, Any], root: Path | None = None) -> list[dict[str, Any]]:
    """The page's cached Glean hits, shaped like Confluence candidates and marked newer or not."""
    path = (root or cache_dir()) / f"{doc['id']}.json"
    if not path.exists():
        return []
    hits = json.loads(path.read_text()).get("hits") or []
    mine = (doc.get("last_modified") or "")[:10]
    out = []
    for i, h in enumerate(hits[:MAX_HITS]):
        date = (h.get("date") or "")[:10]
        out.append({
            "source": h.get("source") or "glean",
            "id": f"glean:{i}",
            "title": h.get("title") or "",
            "url": h.get("url") or "",
            "last_modified": date,
            "newer": bool(date and mine and date > mine),
            "excerpt": (h.get("excerpt") or "")[:EXCERPT_CHARS],
        })
    return out
