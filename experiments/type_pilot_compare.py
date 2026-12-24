"""Compare two taxonomy versions' pilot runs against the current hand labels.

Usage:
    uv run --group experiments python experiments/type_pilot_compare.py v1 v2
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, "experiments")
from type_pilot_common import MODELS  # noqa: E402

LABELS = Path(os.environ.get("ROT_DATA_DIR", "~/context-rot-data")).expanduser() / "labels.json"


def load(tag: str) -> dict[str, dict[str, dict]]:
    preds: dict[str, dict[str, dict]] = defaultdict(dict)
    for line in Path(f"runs/type_pilot/predictions-{tag}.jsonl").read_text().splitlines():
        r = json.loads(line)
        if not r.get("error"):
            preds[r["model"]][r["page_id"]] = r
    return preds


def main() -> None:
    a, b = sys.argv[1:3]
    labels = {k: v for k, v in json.loads(LABELS.read_text())["labels"].items() if v.get("primary")}
    titles = {d["id"]: d["title"] for d in map(json.loads, Path("inventory.jsonl").read_text().splitlines())}
    A, B = load(a), load(b)
    models = [m for m in MODELS if A.get(m) and B.get(m)]

    print(f"{len(labels)} labeled pages\n")
    print(f"| model | strict {a} | strict {b} | lenient {a} | lenient {b} | answers changed, all pages | spec {a} → {b} |")
    print("|---|---|---|---|---|---|---|")
    for m in models:
        def acc(P, lenient=False):
            ok = sum(P[m][i]["primary"] in ({lv["primary"], *lv.get("secondary", [])} if lenient else {lv["primary"]})
                     for i, lv in labels.items() if i in P[m])
            return f"{100 * ok / len(labels):.0f}%"
        changed = sum(A[m][i]["primary"] != B[m][i]["primary"] for i in A[m] if i in B[m])
        spec = (sum(r["primary"] == "spec" for r in A[m].values()), sum(r["primary"] == "spec" for r in B[m].values()))
        print(f"| {m} | {acc(A)} | {acc(B)} | {acc(A, True)} | {acc(B, True)} | {changed} | {spec[0]} → {spec[1]} |")

    print(f"\nLabeled pages whose answer changed ({b} vs {a}):\n")
    for i, lv in labels.items():
        ch = {m: (A[m][i]["primary"], B[m][i]["primary"]) for m in models if A[m][i]["primary"] != B[m][i]["primary"]}
        if ch:
            cells = ", ".join(f"{m} {x}→{y}{' ✓' if y == lv['primary'] else ''}" for m, (x, y) in ch.items())
            print(f"- {titles[i][:60]} (label {lv['primary']}): {cells}")

    for tag, P in ((a, A), (b, B)):
        unan = [i for i in labels if len({P[m][i]["primary"] for m in models}) == 1]
        wrong = [i for i in unan if P[models[0]][i]["primary"] != labels[i]["primary"]]
        print(f"\n{tag}: all {len(models)} models agree on {len(unan)} labeled pages; {len(wrong)} of those differ from the label")

    mix = {tag: Counter(r["primary"] for m in models for r in P[m].values()) for tag, P in ((a, A), (b, B))}
    print(f"\nPredicted mix, all models pooled ({a} → {b}): " +
          ", ".join(f"{t} {mix[a][t]}→{mix[b][t]}" for t in sorted(set(mix[a]) | set(mix[b]), key=lambda t: -mix[b][t])))


if __name__ == "__main__":
    main()
