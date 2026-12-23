"""Parse Confluence storage-format XHTML into text, headings, macros and structure counts."""

from __future__ import annotations

import re
from collections import Counter
from html.parser import HTMLParser

STRUCT_KEYS = [
    "words", "headings", "tables", "rows", "list_items", "links", "page_links",
    "mentions", "tasks", "dates", "images", "code", "macros",
]


class StorageParser(HTMLParser):
    """Pulls text, headings, macro names and structure counts from storage XHTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.headings: list[str] = []
        self.macros: list[str] = []
        self.counts: Counter[str] = Counter()
        self._in_heading = 0
        self._skip = 0  # inside a code/plain-text macro body

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if re.fullmatch(r"h[1-6]", tag):
            self._in_heading += 1
            self.counts["headings"] += 1
            self.headings.append("")
        elif tag == "table":
            self.counts["tables"] += 1
        elif tag == "tr":
            self.counts["rows"] += 1
        elif tag == "li":
            self.counts["list_items"] += 1
        elif tag == "a":
            self.counts["links"] += 1
        elif tag == "ac:link":
            self.counts["page_links"] += 1
        elif tag == "ri:user":
            self.counts["mentions"] += 1
        elif tag == "ac:task":
            self.counts["tasks"] += 1
        elif tag == "time":
            self.counts["dates"] += 1
        elif tag == "ac:image":
            self.counts["images"] += 1
        elif tag in ("ac:structured-macro", "ac:adf-extension"):
            name = a.get("ac:name") or "adf"
            self.macros.append(name)
            self.counts["macros"] += 1
            if name == "code":
                self.counts["code"] += 1
        elif tag == "ac:plain-text-body":
            self._skip += 1

    def handle_endtag(self, tag):
        if re.fullmatch(r"h[1-6]", tag) and self._in_heading:
            self._in_heading -= 1
        elif tag == "ac:plain-text-body" and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._skip:
            return
        self.text.append(data)
        if self._in_heading and self.headings:
            self.headings[-1] += data


def parse(body: str) -> dict:
    p = StorageParser()
    p.feed(body)
    text = re.sub(r"\s+", " ", " ".join(p.text)).strip()
    p.counts["words"] = len(text.split())
    return {
        "text": text,
        "headings": [h.strip() for h in p.headings if h.strip()],
        "macros": p.macros,
        "counts": {k: p.counts.get(k, 0) for k in STRUCT_KEYS},
    }
