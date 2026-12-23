"""The public LaunchDarkly docs as a reference corpus, searched locally.

`llms-full.txt` (every docs page as markdown in one file, about 12 MB) is
cached under `runs/cache/docs/` for a day and split into passages, which are
searched with BM25. Queries never leave this machine: the docs site offers a
search endpoint, but its queries would be claims taken from internal pages.
"""

from __future__ import annotations

import math
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import httpx

FULL_URL = "https://launchdarkly.com/docs/llms-full.txt"
MAX_AGE_S = 24 * 3600
PASSAGE_CHARS = 1000

_PAGE = re.compile(r"^# (?P<title>.+)\nSource: (?P<url>https://\S+)\n", re.M)
_WORD = re.compile(r"[a-z0-9][a-z0-9.+-]*")
STOP = frozenset(
    "a an and are as at be by can do does for from has have how i in is it its of on or that the "
    "this to was we were what when which will with you your our not no use using used".split()
)
K1, B = 1.2, 0.75


def tokens(text: str) -> list[str]:
    return [w.strip(".-") for w in _WORD.findall(text.lower()) if w.strip(".-") not in STOP]


@dataclass(frozen=True)
class Passage:
    title: str
    url: str
    text: str


def parse_full(text: str, passage_chars: int = PASSAGE_CHARS) -> list[Passage]:
    """Split the snapshot into pages at `# Title` + `Source: url`, then into passages of whole paragraphs."""
    starts = list(_PAGE.finditer(text))
    out: list[Passage] = []
    for i, m in enumerate(starts):
        body = text[m.end(): starts[i + 1].start() if i + 1 < len(starts) else len(text)]
        buf = ""
        for para in (p.strip() for p in re.split(r"\n\s*\n", body)):
            if not para:
                continue
            if buf and len(buf) + len(para) > passage_chars:
                out.append(Passage(m["title"], m["url"], buf))
                buf = ""
            buf = f"{buf}\n\n{para}" if buf else para[: passage_chars * 2]
        if buf:
            out.append(Passage(m["title"], m["url"], buf))
    return out


class PublicDocs:
    def __init__(self, cache_dir: Path = Path("runs/cache/docs"), client: httpx.Client | None = None,
                 text: str | None = None) -> None:
        if text is None:
            cache_dir.mkdir(parents=True, exist_ok=True)
            text = self._cached(client or httpx.Client(timeout=60.0, follow_redirects=True),
                                FULL_URL, cache_dir / "llms-full.txt")
        self.passages = parse_full(text)
        self._postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self._len: list[int] = []
        for i, p in enumerate(self.passages):
            tf = Counter(tokens(f"{p.title} {p.title} {p.text}"))  # the title counts twice
            self._len.append(sum(tf.values()))
            for t, c in tf.items():
                self._postings[t].append((i, c))
        n = len(self.passages)
        self._avg = sum(self._len) / max(n, 1)
        self._idf = {t: math.log(1 + (n - len(ps) + 0.5) / (len(ps) + 0.5)) for t, ps in self._postings.items()}

    @staticmethod
    def _cached(client: httpx.Client, url: str, path: Path) -> str:
        if path.exists() and time.time() - path.stat().st_mtime < MAX_AGE_S:
            return path.read_text(encoding="utf-8")
        resp = client.get(url)
        resp.raise_for_status()
        path.write_text(resp.text, encoding="utf-8")
        return resp.text

    def search(self, query: str, k: int = 3, per_page: int = 1) -> list[tuple[float, Passage]]:
        scores: dict[int, float] = defaultdict(float)
        for t in set(tokens(query)):
            idf = self._idf.get(t)
            if idf is None:
                continue
            for i, tf in self._postings[t]:
                scores[i] += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * self._len[i] / self._avg))
        out, seen = [], Counter()
        for i, s in sorted(scores.items(), key=lambda x: -x[1]):
            p = self.passages[i]
            if seen[p.title] < per_page:  # some pages appear twice under different URLs
                out.append((s, p))
                seen[p.title] += 1
            if len(out) >= k:
                break
        return out

    def evidence(self, query: str, k: int = 3, chars: int = 1000) -> list[dict]:
        """The best-matching passages for a claim, for the verifier to read."""
        return [{"source": "public-docs", "title": p.title, "url": p.url, "score": round(s, 2),
                 "excerpt": p.text[:chars]} for s, p in self.search(query, k)]
