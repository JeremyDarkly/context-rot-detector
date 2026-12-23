"""Unsupervised look at what kinds of page are in the inventory.

Two views of each page, clustered separately:
  text      TF-IDF over the body text (expected to split by topic)
  structure TF-IDF over headings and Confluence macro names, plus log counts
            of tables, lists, links, mentions, tasks, dates and length
            (meant to split by genre)

Everything runs locally. Reads inventory.jsonl and runs/cache/bodies/
(see fetch_bodies.py); writes runs/clusters.json. All gitignored.

    uv run --group experiments python experiments/cluster_pages.py [--k N]
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

import numpy as np
from sklearn.cluster import KMeans
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import StandardScaler, normalize

CACHE = Path("runs/cache/bodies")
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


# Rough title-only mapping to the draft taxonomy, for comparison only.
DRAFT_RULES = [
    ("stub", r"^untitled|^https?://|^overview$"),
    ("template", r"template"),
    ("meeting-notes", r"^\d{4}-\d{2}-\d{2}|sync|kickoff|meeting|review$|check-in"),
    ("decision-record", r"daci|go/no-go|recommendation"),
    ("spec", r"\bprd\b|requirements|prototype"),
    ("plan", r"roadmap|goals|targets|release plan|planning|strategy"),
    ("launch", r"launch|run-of-show|announcement"),
    ("status-report", r"sitrep|summary|metrics|usage"),
    ("research", r"evidence|assessment|results|feedback|interview|competitive|market"),
    ("hub", r"resource|directory|resources"),
    ("enablement", r"battlecard|demo|call prep|pov|toolkit|use cases"),
    ("reference", r"reference|feature matrix|data handling"),
]


def draft_label(title: str) -> str:
    t = title.lower()
    for label, pattern in DRAFT_RULES:
        if re.search(pattern, t):
            return label
    return "?"


def pick_k(X: np.ndarray, ks: range, seed: int = 0) -> tuple[int, dict[int, float]]:
    scores = {}
    for k in ks:
        labels = KMeans(k, n_init=20, random_state=seed).fit_predict(X)
        scores[k] = float(silhouette_score(X, labels, metric="cosine"))
    return max(scores, key=scores.get), scores


def lsa(matrix, dims: int, seed: int = 0) -> np.ndarray:
    dims = min(dims, matrix.shape[1] - 1)
    return normalize(TruncatedSVD(dims, random_state=seed).fit_transform(matrix))


def describe(name, labels, docs, terms_by_cluster, k):
    print(f"\n=== {name}: k={k} ===")
    for c in range(k):
        idx = [i for i, l in enumerate(labels) if l == c]
        drafts = Counter(docs[i]["draft"] for i in idx).most_common(4)
        print(f"\n[{c}] {len(idx)} pages | terms: {', '.join(terms_by_cluster[c])}")
        print(f"    draft types: {', '.join(f'{d} {n}' for d, n in drafts)}")
        for i in idx[:7]:
            print(f"    - {docs[i]['title'][:80]}")


def top_terms(tfidf, vectorizer, labels, k, n=8):
    vocab = np.array(vectorizer.get_feature_names_out())
    out = {}
    for c in range(k):
        mask = labels == c
        mean = np.asarray(tfidf[mask].mean(axis=0)).ravel()
        out[c] = list(vocab[mean.argsort()[::-1][:n]])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, help="force k for both views")
    args = ap.parse_args()

    docs = []
    for line in Path("inventory.jsonl").read_text().splitlines():
        d = json.loads(line)
        body = json.loads((CACHE / f"{d['id']}.json").read_text())["body"]
        docs.append({**d, **parse(body), "draft": draft_label(d["title"])})

    # View A: body text.
    text_vec = TfidfVectorizer(
        stop_words="english", min_df=2, max_df=0.6, sublinear_tf=True,
        token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z-]{2,}\b",
    )
    text_tfidf = text_vec.fit_transform(d["title"] + " " + d["text"] for d in docs)
    XA = lsa(text_tfidf, 60)

    # View B: headings + macro names + structure counts.
    struct_docs = [
        " ".join(d["headings"]) + " " + " ".join(f"macro_{m.replace('-', '_')}" for m in d["macros"])
        for d in docs
    ]
    struct_vec = TfidfVectorizer(
        stop_words="english", min_df=2, sublinear_tf=True,
        token_pattern=r"(?u)\b[a-zA-Z_][a-zA-Z_-]{2,}\b",
    )
    struct_tfidf = struct_vec.fit_transform(struct_docs)
    counts = np.log1p(np.array([[d["counts"][k] for k in STRUCT_KEYS] for d in docs], float))
    counts = StandardScaler().fit_transform(counts) * 0.15
    XB = normalize(np.hstack([lsa(struct_tfidf, 40), counts]))

    ks = range(4, 17)
    kA, sA = (args.k, {}) if args.k else pick_k(XA, ks)
    kB, sB = (args.k, {}) if args.k else pick_k(XB, ks)
    if sA:
        print("silhouette text:     ", {k: round(v, 3) for k, v in sA.items()})
        print("silhouette structure:", {k: round(v, 3) for k, v in sB.items()})

    la = KMeans(kA, n_init=20, random_state=0).fit_predict(XA)
    lb = KMeans(kB, n_init=20, random_state=0).fit_predict(XB)

    describe("TEXT view", la, docs, top_terms(text_tfidf, text_vec, la, kA), kA)
    describe("STRUCTURE view", lb, docs, top_terms(struct_tfidf, struct_vec, lb, kB), kB)

    draft = [d["draft"] for d in docs]
    known = [i for i, x in enumerate(draft) if x != "?"]
    print(f"\ndraft-labeled by title rules: {len(known)}/{len(docs)}")
    print("ARI vs draft taxonomy: text",
          round(adjusted_rand_score([draft[i] for i in known], la[known]), 3),
          "| structure", round(adjusted_rand_score([draft[i] for i in known], lb[known]), 3),
          "| text vs structure", round(adjusted_rand_score(la, lb), 3))

    Path("runs").mkdir(exist_ok=True)
    Path("runs/clusters.json").write_text(json.dumps(
        [{"id": d["id"], "title": d["title"], "draft": d["draft"],
          "text_cluster": int(a), "structure_cluster": int(b)}
         for d, a, b in zip(docs, la, lb)], indent=1))


if __name__ == "__main__":
    main()
