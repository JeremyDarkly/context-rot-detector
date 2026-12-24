"""Score the page-type pilot against the hand labels and write runs/type_pilot/report.md.

Metrics per model, on labeled pages: strict accuracy (primary = your primary), lenient
accuracy (primary is your primary or one of your secondaries), macro-F1 on primary,
calibration by confidence bucket, latency, tokens and cost. Across all pages: where the
models disagree, as a #queue link for the labeler. Usage:
    uv run --group experiments python experiments/type_pilot_report.py v2
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, "experiments")
from type_pilot_common import MODELS  # noqa: E402

LABELS = Path(os.environ.get("ROT_DATA_DIR", "~/context-rot-data")).expanduser() / "labels.json"
# USD per token, from the LaunchDarkly model catalog
COST = {"jev": (2.1e-8, 0), "haiku": (1.1e-7, 5.5e-7), "sonnet": (2.2e-6, 1.1e-5), "opus": (4.4e-6, 2.2e-5)}


def macro_f1(pairs: list[tuple[str, str | None]]) -> float:
    classes = {t for t, _ in pairs}
    f1s = []
    for c in classes:
        tp = sum(1 for t, p in pairs if t == c and p == c)
        fp = sum(1 for t, p in pairs if t != c and p == c)
        fn = sum(1 for t, p in pairs if t == c and p != c)
        f1s.append(0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn))
    return sum(f1s) / len(f1s) if f1s else 0.0


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def main() -> None:
    tag = sys.argv[1] if len(sys.argv) > 1 else "v2"
    PRED = Path(f"runs/type_pilot/predictions-{tag}.jsonl")
    REPORT = Path(f"runs/type_pilot/report-{tag}.md")
    labels = {k: v for k, v in json.loads(LABELS.read_text())["labels"].items() if v.get("primary")}
    titles = {d["id"]: d["title"] for d in map(json.loads, Path("inventory.jsonl").read_text().splitlines())}
    preds: dict[str, dict[str, dict]] = defaultdict(dict)  # model -> page -> rec (last wins)
    for line in PRED.read_text().splitlines():
        r = json.loads(line)
        if not r.get("error"):
            preds[r["model"]][r["page_id"]] = r
    models = [m for m in MODELS if preds.get(m)]

    out = [f"# Page-type pilot, taxonomy {tag}\n\n{len(labels)} labeled pages, {len(titles)} pages in all. "
           f"Models with results: {', '.join(models)}.\n"]

    out.append("## Scores on labeled pages\n")
    out.append("| model | n | strict | lenient | macro-F1 | p50 latency | p95 latency | tokens in/out per page | cost, all pages |")
    out.append("|---|---|---|---|---|---|---|---|---|")
    for m in models:
        P = preds[m]
        lab = [(pid, lv) for pid, lv in labels.items() if pid in P]
        strict = sum(P[pid]["primary"] == lv["primary"] for pid, lv in lab)
        lenient = sum(P[pid]["primary"] in {lv["primary"], *lv.get("secondary", [])} for pid, lv in lab)
        f1 = macro_f1([(lv["primary"], P[pid]["primary"]) for pid, lv in lab])
        lat = sorted(r["latency_s"] for r in P.values())
        tin = statistics.mean(r["input_tokens"] for r in P.values())
        tout = statistics.mean(r["output_tokens"] for r in P.values())
        cost = sum(r["input_tokens"] * COST[m][0] + r["output_tokens"] * COST[m][1] for r in P.values())
        n = len(lab)
        out.append(f"| {m} | {n} | {pct(strict / n)} | {pct(lenient / n)} | {f1:.2f} | "
                   f"{lat[len(lat) // 2]:.2f}s | {lat[int(len(lat) * 0.95)]:.2f}s | "
                   f"{tin:.0f} / {tout:.0f} | ${cost:.3f} ({len(P)} pages) |")

    out.append("\n## Calibration (labeled pages, strict)\n")
    out.append("| model | conf < 0.6 | 0.6–0.8 | 0.8–0.95 | ≥ 0.95 |")
    out.append("|---|---|---|---|---|")
    for m in models:
        buckets = defaultdict(list)
        for pid, lv in labels.items():
            r = preds[m].get(pid)
            if r and r.get("confidence") is not None:
                c = r["confidence"]
                b = 0 if c < 0.6 else 1 if c < 0.8 else 2 if c < 0.95 else 3
                buckets[b].append(r["primary"] == lv["primary"])
        cells = [f"{pct(sum(v) / len(v))} of {len(v)}" if (v := buckets[b]) else "–" for b in range(4)]
        out.append(f"| {m} | " + " | ".join(cells) + " |")

    out.append("\n## Misses on labeled pages\n")
    out.append("| page | your label | " + " | ".join(models) + " |")
    out.append("|---|---|" + "---|" * len(models))
    for pid, lv in sorted(labels.items(), key=lambda kv: kv[1]["primary"]):
        got = [preds[m].get(pid, {}).get("primary") for m in models]
        if any(g != lv["primary"] for g in got):
            sec = f" (+{', '.join(lv['secondary'])})" if lv.get("secondary") else ""
            cells = [f"**{g}**" if g == lv["primary"] else (g or "–") for g in got]
            out.append(f"| {titles.get(pid, pid)[:60]} | {lv['primary']}{sec} | " + " | ".join(cells) + " |")

    out.append("\n## Confusion (labeled pages)\n")
    for m in models:
        conf = Counter((lv["primary"], preds[m][pid]["primary"]) for pid, lv in labels.items()
                       if pid in preds[m] and preds[m][pid]["primary"] != lv["primary"])
        if conf:
            out.append(f"- **{m}**: " + ", ".join(f"{t} → {p} ×{n}" for (t, p), n in conf.most_common()))

    out.append("\n## Predicted mix, all pages\n")
    out.append("| type | your labels | " + " | ".join(models) + " |")
    out.append("|---|---|" + "---|" * len(models))
    mixes = {m: Counter(r["primary"] for r in preds[m].values()) for m in models}
    lab_mix = Counter(v["primary"] for v in labels.values())
    for t in sorted({t for c in mixes.values() for t in c} | set(lab_mix), key=lambda t: -(lab_mix[t] + sum(c[t] for c in mixes.values()))):
        out.append(f"| {t} | {lab_mix[t]} | " + " | ".join(str(mixes[m][t]) for m in models) + " |")

    # Next pages to label: unlabeled, models disagree most, then lowest confidence.
    unl = [pid for pid in titles if pid not in labels]
    def contested(pid: str) -> tuple:
        votes = [preds[m][pid]["primary"] for m in models if pid in preds[m]]
        confs = [preds[m][pid].get("confidence") or 0 for m in models if pid in preds[m]]
        return (-len(set(votes)), statistics.mean(confs) if confs else 1)
    nxt = sorted(unl, key=contested)[:15]
    out.append("\n## Next to label\n")
    out.append("Unlabeled pages where the models disagree most, then where they are least sure "
               "(with one model, lowest confidence first).\n")
    out.append(f"http://127.0.0.1:8765/#queue={','.join(nxt)}\n")
    for pid in nxt:
        out.append(f"- {titles[pid]}")

    REPORT.write_text("\n".join(out) + "\n")
    print("\n".join(out[:12 + len(models)]))
    print(f"\nfull report: {REPORT}")


if __name__ == "__main__":
    main()
