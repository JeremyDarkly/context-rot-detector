"""Related pages from Confluence: site-wide search for superseding pages, and the page's family
(parent, siblings, children) for signs that its project paused or moved on.

The query is built from the page's own title and headings and goes only to
Confluence, through the same read-only token as the inventory.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..sources.confluence import ConfluenceSource
from .public_docs import tokens

GENERIC = frozenset(
    "page overview notes meeting doc docs draft copy new old v1 v2 v3 update updates plan "
    "jeremy home untitled launchdarkly ld".split()
)


def query_terms(title: str, headings: Sequence[str] = (), n: int = 6) -> list[str]:
    """Distinctive words from the title first, then the headings."""
    seen: list[str] = []
    for text in (title, *headings):
        for t in tokens(text):
            if len(t) > 2 and t not in GENERIC and not t.isdigit() and t not in seen:
                seen.append(t)
            if len(seen) >= n:
                return seen
    return seen


def related_cql(terms: Sequence[str], exclude_id: str) -> str:
    text = " ".join(t.replace('"', "") for t in terms)
    # siteSearch ranks by relevance; `title ~ "a b c"` needs every word and finds almost nothing.
    return f'type = page AND id != {int(exclude_id)} AND siteSearch ~ "{text}"'


def related_pages(
    source: ConfluenceSource, doc: Mapping[str, Any], headings: Sequence[str] = (), limit: int = 8
) -> list[dict[str, Any]]:
    """Pages anywhere on the site that match the title and headings, most relevant first."""
    terms = query_terms(doc["title"], headings)
    if not terms:
        return []
    found = source.search(related_cql(terms, doc["id"]), limit=limit)
    mine = doc.get("last_modified") or ""
    return [
        {
            "source": "confluence",
            "id": d.id,
            "title": d.title,
            "space": d.container_name,
            "creator": d.creator_name,
            "last_modified": d.last_modified,
            "newer": bool(d.last_modified and mine and d.last_modified > mine),
            "excerpt": excerpt[:400],
        }
        for d, excerpt in found
    ]


FAMILY_CACHE = Path("runs/cache/family")
FAMILY_TEXT_CHARS = 400


def _start_of(source: ConfluenceSource, page_id: str, version: int | None) -> str:
    """The first few hundred characters of a page's text, cached by version. Status banners sit here."""
    from ..storage import parse

    FAMILY_CACHE.mkdir(parents=True, exist_ok=True)
    path = FAMILY_CACHE / f"{page_id}.json"
    if path.exists():
        cached = json.loads(path.read_text())
        if cached.get("version") == version:
            return cached["text"]
    content = source.get_content(page_id)
    text = parse(content.body)["text"][:FAMILY_TEXT_CHARS]
    path.write_text(json.dumps({"version": content.version, "text": text}))
    return text


def family(source: ConfluenceSource, page_id: str, siblings: int = 8, children: int = 5) -> dict[str, Any]:
    """The page's parent, its most recently changed siblings and its children, each with the start of its text.

    A paused or finished project usually shows up here first: a banner on the
    parent or on sibling pages, or newer siblings that carry the work on.
    """
    page = source._get(f"/wiki/rest/api/content/{int(page_id)}", {"expand": "ancestors"})
    ancestors = page.get("ancestors") or []
    out: dict[str, Any] = {"parent": None, "siblings": [], "children": []}

    def entry(d) -> dict[str, Any]:
        return {"id": d.id, "title": d.title, "last_modified": d.last_modified,
                "creator": d.creator_name, "start": _start_of(source, d.id, d.version)}

    if ancestors:
        parent_id = str(ancestors[-1]["id"])
        found = source.search(f"type = page AND id = {int(parent_id)}", limit=1)
        if found:
            out["parent"] = entry(found[0][0])
        sib = source.search(f"type = page AND parent = {int(parent_id)} AND id != {int(page_id)} "
                            "ORDER BY lastmodified DESC", limit=siblings)
        out["siblings"] = [entry(d) for d, _ in sib]
    kids = source.search(f"type = page AND parent = {int(page_id)} ORDER BY lastmodified DESC", limit=children)
    out["children"] = [entry(d) for d, _ in kids]
    return out
