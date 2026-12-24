"""Inventory: list every in-scope doc, dedupe, and snapshot to inventory.jsonl.

Plain code, not an agent. The output contains internal page metadata and is
gitignored; never commit it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

from .sources.base import Doc, Source
from .sources.confluence import ConfluenceError, ConfluenceSource


def dedupe(docs: Iterable[Doc]) -> list[Doc]:
    """Keep one entry per source:id, preferring the highest version."""
    best: dict[str, Doc] = {}
    for doc in docs:
        current = best.get(doc.key)
        if current is None or (doc.version or 0) > (current.version or 0):
            best[doc.key] = doc
    return sorted(best.values(), key=lambda d: (d.source, d.id))


def write_snapshot(docs: list[Doc], path: Path, snapshot_at: str) -> None:
    """Write atomically so a failed run never leaves a half-written snapshot."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for doc in docs:
            f.write(json.dumps({**doc.to_dict(), "snapshot_at": snapshot_at}) + "\n")
    os.replace(tmp, path)


def run(sources: list[Source], out: Path) -> list[Doc]:
    snapshot_at = datetime.now(UTC).isoformat(timespec="seconds")
    docs = dedupe(doc for source in sources for doc in source.list_docs())
    write_snapshot(docs, out, snapshot_at)
    return docs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("inventory.jsonl"))
    args = parser.parse_args(argv)

    # .env sits in the main checkout; worktrees live below it, so search upward.
    load_dotenv(find_dotenv(usecwd=True))

    try:
        docs = run([ConfluenceSource.from_env()], args.out)
    except ConfluenceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(f"{len(docs)} docs -> {args.out}")
    for name, n in Counter(d.creator_name or "?" for d in docs).most_common():
        print(f"  {n:4d}  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
