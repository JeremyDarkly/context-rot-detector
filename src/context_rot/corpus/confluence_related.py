"""Candidate newer pages for superseded-doc detection, from a site-wide Confluence search.

The query is built from the page's own title and headings and goes only to
Confluence, through the same read-only token as the inventory.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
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
