"""Page typing with Jev: the taxonomy snippet, the page input and Jev's answer.

Shared by the rot pipeline and the type pilot (experiments/type_pilot_*.py).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from ..storage import parse

SNIPPET_KEY = "page-taxonomy"
JEV_KEY = "page-type-jev"
MAX_CHARS = 8000

_TYPE_LINE = re.compile(r"^- ([a-z][a-z-]*): (.+)$")


def parse_snippet_types(text: str) -> dict[str, str]:
    """`- key: description` lines from the taxonomy snippet, in order."""
    types = {}
    for line in text.splitlines():
        m = _TYPE_LINE.match(line.strip())
        if m:
            types[m.group(1)] = m.group(2)
    if len(set(types.values())) != len(types):
        raise ValueError("type descriptions must be unique: Jev reports the description, not the key")
    return types


def page_input(doc: Mapping[str, Any], body: str, max_chars: int = MAX_CHARS) -> str:
    p = parse(body)
    return (
        f"Title: {doc['title']}\nSpace: {doc['container_name']}\n"
        f"Headings: {' | '.join(p['headings'][:30])}\n"
        f"Macros: {', '.join(sorted(set(p['macros'])))}\n\n{p['text'][:max_chars]}"
    )


def parse_jev(output: str, types: Mapping[str, str]) -> dict[str, Any]:
    by_desc = {v: k for k, v in types.items()}
    result = next(r for r in json.loads(output)["results"] if r["key"] == "page-type")
    primary = by_desc.get(result["reason"], result["reason"] if result["reason"] in types else None)
    return {"primary": primary, "secondary": [], "confidence": result["score"]}


def load_types() -> tuple[dict[str, str], int]:
    from ..ld_api import PROJECT, check, client

    with client() as c:
        snippet = check(c.get(f"/projects/{PROJECT}/ai-configs/prompt-snippets/{SNIPPET_KEY}"))
    return parse_snippet_types(snippet["text"]), snippet["version"]
