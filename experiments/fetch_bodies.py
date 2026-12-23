"""Fetch every inventory page body into runs/cache/bodies/ (gitignored).

Skips pages whose cached version matches the inventory version.
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

from context_rot.sources.confluence import ConfluenceSource

CACHE = Path("runs/cache/bodies")


def main() -> int:
    load_dotenv(find_dotenv(usecwd=True))
    CACHE.mkdir(parents=True, exist_ok=True)
    docs = [json.loads(l) for l in Path("inventory.jsonl").read_text().splitlines()]
    src = ConfluenceSource.from_env()

    def fetch(doc):
        path = CACHE / f"{doc['id']}.json"
        if path.exists() and json.loads(path.read_text()).get("version") == doc["version"]:
            return "cached"
        c = src.get_content(doc["id"])
        path.write_text(json.dumps({"id": c.id, "version": c.version, "body": c.body}))
        return "fetched"

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(fetch, docs))
    print({r: results.count(r) for r in set(results)}, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
