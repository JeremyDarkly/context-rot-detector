"""The public LaunchDarkly docs as a reference corpus, searched locally.

The index (`llms.txt`) and every page fetched from it are cached under
`runs/cache/docs/`. Queries never leave this machine: the docs site offers a
search endpoint, but its queries would be claims taken from internal pages.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import httpx

INDEX_URL = "https://launchdarkly.com/docs/llms.txt"
INDEX_MAX_AGE_S = 24 * 3600
PAGE_MAX_AGE_S = 7 * 24 * 3600

_LINK = re.compile(r"^- \[(?P<title>[^\]]+)\]\((?P<url>https://launchdarkly\.com/docs/[^)\s]+)\)(?:: (?P<desc>.*))?$")
_WORD = re.compile(r"[a-z0-9][a-z0-9.+-]*")
STOP = frozenset(
    "a an and are as at be by can do does for from has have how i in is it its of on or that the "
    "this to was we were what when which will with you your our not no use using used".split()
)


def tokens(text: str) -> list[str]:
    return [w.strip(".-") for w in _WORD.findall(text.lower()) if w.strip(".-") not in STOP]


@dataclass(frozen=True)
class DocPage:
    title: str
    url: str
    description: str
    section: str


def parse_index(text: str) -> list[DocPage]:
    pages, section = [], ""
    for line in text.splitlines():
        if line.startswith("#"):
            section = line.lstrip("#").strip()
            continue
        m = _LINK.match(line.strip())
        if m:
            pages.append(DocPage(m["title"], m["url"], m["desc"] or "", section))
    return pages


class PublicDocs:
    def __init__(self, cache_dir: Path = Path("runs/cache/docs"), client: httpx.Client | None = None) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._client = client or httpx.Client(timeout=30.0, follow_redirects=True)
        self.pages = parse_index(self._cached(INDEX_URL, self.cache_dir / "llms.txt", INDEX_MAX_AGE_S))
        self._docs = [Counter(tokens(f"{p.title} {p.title} {p.description} {p.section}")) for p in self.pages]
        df = Counter(t for d in self._docs for t in d)
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
        self._avg = sum(sum(d.values()) for d in self._docs) / max(n, 1)

    def _cached(self, url: str, path: Path, max_age: float) -> str:
        if path.exists() and time.time() - path.stat().st_mtime < max_age:
            return path.read_text(encoding="utf-8")
        resp = self._client.get(url)
        resp.raise_for_status()
        path.write_text(resp.text, encoding="utf-8")
        return resp.text

    def search(self, query: str, k: int = 3) -> list[tuple[float, DocPage]]:
        """BM25 over title, description and section."""
        q = set(tokens(query))
        scored = []
        for page, doc in zip(self.pages, self._docs, strict=True):
            length = sum(doc.values())
            s = 0.0
            for t in q & doc.keys():
                tf = doc[t]
                s += self._idf[t] * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / self._avg))
            if s > 0:
                scored.append((s, page))
        scored.sort(key=lambda x: -x[0])
        return scored[:k]

    def text(self, page: DocPage) -> str:
        name = hashlib.sha1(page.url.encode()).hexdigest()[:16] + ".md"
        return self._cached(page.url, self.cache_dir / name, PAGE_MAX_AGE_S)

    def evidence(self, query: str, k: int = 2, chars: int = 1500) -> list[dict]:
        """The best-matching passages for a claim, for the verifier to read."""
        out = []
        for score, page in self.search(query, k):
            try:
                body = self.text(page)
            except httpx.HTTPError:
                continue
            out.append({"source": "public-docs", "title": page.title, "url": page.url.removesuffix(".md"),
                        "score": round(score, 2), "excerpt": best_window(body, query, chars)})
        return out


def best_window(body: str, query: str, chars: int) -> str:
    """The paragraph run with the most query terms, up to `chars` characters."""
    body = re.sub(r"^---\n.*?\n---\n", "", body, flags=re.S)  # front matter
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    if not paras:
        return ""
    q = set(tokens(query))
    best_i = max(range(len(paras)), key=lambda i: len(q & set(tokens(paras[i]))))
    out, i = [], best_i
    while i < len(paras) and sum(len(p) for p in out) < chars:
        out.append(paras[i])
        i += 1
    return "\n\n".join(out)[:chars]

