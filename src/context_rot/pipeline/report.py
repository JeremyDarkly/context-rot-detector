"""Score a rot run against the hand labels and write runs/rot/<run id>/report.md.

The report opens with a labeler link that queues every rot-labeled page in the
run, the pages where the pipeline disagrees with the label first. Rescore from
that link before reading the rest, so the pipeline's answers don't anchor you.
Usage:
    uv run rot-report runs/rot/<run id>
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from .run import labels_path

STATUSES = ["current", "partly-stale", "stale", "unsure"]
REASONS = ["wrong-facts", "renamed", "broken-links", "departed-owner", "stale-tickets",
           "superseded", "project-ended", "period-ended", "audience-gone"]
LABELER = "http://127.0.0.1:8765"


def stale_ish(status: str | None) -> bool | None:
    """Collapse to "needs attention or not"; unsure is neither."""
    return None if status in (None, "unsure") else status != "current"


def score(records: list[dict], labels: dict[str, dict]) -> dict[str, Any]:
    pairs = [(r, labels[r["page_id"]]["rot"]) for r in records
             if not r.get("error") and labels.get(r["page_id"], {}).get("rot")]
    exact = sum(r["verdict"]["status"] == g["status"] for r, g in pairs)
    binary = [(stale_ish(r["verdict"]["status"]), stale_ish(g["status"])) for r, g in pairs]
    binary = [(p, g) for p, g in binary if p is not None and g is not None]
    tp = sum(p and g for p, g in binary)
    fp = sum(p and not g for p, g in binary)
    fn = sum(g and not p for p, g in binary)
    confusion = Counter((g["status"], r["verdict"]["status"]) for r, g in pairs)
    reasons = {}
    for reason in REASONS:
        pred = {r["page_id"] for r, _ in pairs if reason in r["verdict"]["micro"] + r["verdict"]["macro"]}
        gold = {r["page_id"] for r, g in pairs if reason in g["micro"] + g["macro"]}
        if pred or gold:
            reasons[reason] = {"predicted": len(pred), "labeled": len(gold), "both": len(pred & gold)}
    recs = [(r["verdict"]["recommendation"], g["recommendation"]) for r, g in pairs if g.get("recommendation")]
    return {
        "n": len(pairs), "exact": exact, "confusion": confusion, "reasons": reasons,
        "binary_n": len(binary), "binary_agree": sum(p == g for p, g in binary),
        "precision": tp / (tp + fp) if tp + fp else None, "recall": tp / (tp + fn) if tp + fn else None,
        "rec_n": len(recs), "rec_agree": sum(p == g for p, g in recs), "pairs": pairs,
    }


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({a / b:.0%})" if b else "n/a"


def rescore_queue(pairs: list[tuple[dict, dict]]) -> list[str]:
    """Disagreements first (biggest gap first), then the rest."""
    rank = {s: i for i, s in enumerate(["current", "partly-stale", "stale"])}

    def gap(p: tuple[dict, dict]) -> int:
        a, b = p[0]["verdict"]["status"], p[1]["status"]
        if a == b:
            return -1
        return abs(rank.get(a, 1) - rank.get(b, 1)) if a in rank and b in rank else 0

    return [r["page_id"] for r, _ in sorted(pairs, key=lambda p: (-gap(p), p[0]["page_id"]))]


def render(run_dir: Path, records: list[dict], labels: dict[str, dict], inventory: dict[str, dict]) -> str:
    s = score(records, labels)
    ok = [r for r in records if not r.get("error")]
    queue = rescore_queue(s["pairs"])
    n_dis = sum(1 for r, g in s["pairs"] if r["verdict"]["status"] != g["status"])
    out = [f"# Rot run {run_dir.name}", ""]
    out += ["## Rescore your labels first", "",
            f"Opens the labeler with the {len(queue)} rot-labeled pages in this run, the {n_dis} disagreements first. "
            "Rescore before reading on, so the pipeline's answers don't anchor you. Every save is backed up.", "",
            f"{LABELER}/#queue={','.join(queue)}", ""]
    out += ["## Agreement with the labels", "",
            f"- Pages scored: {s['n']} of {len(records)} in the run ({len(records) - len(ok)} errors)",
            f"- Exact status: {pct(s['exact'], s['n'])}",
            f"- Needs attention or not (current vs partly-stale/stale, unsure left out): {pct(s['binary_agree'], s['binary_n'])}",
            "- Flagging pages that need attention: precision "
            + (f"{s['precision']:.0%}" if s["precision"] is not None else "n/a") + ", recall "
            + (f"{s['recall']:.0%}" if s["recall"] is not None else "n/a"),
            f"- Recommendation, where you gave one: {pct(s['rec_agree'], s['rec_n'])}", ""]
    out += ["Label mix is heavily `current`, so exact agreement flatters a pipeline that says current a lot. "
            "Precision and recall on the needs-attention call are the numbers to watch.", ""]
    out += ["### Confusion (rows: your label, columns: pipeline)", "",
            "| label \\ pipeline | " + " | ".join(STATUSES) + " |", "|---|" + "---|" * len(STATUSES)]
    for g in STATUSES:
        out.append(f"| {g} | " + " | ".join(str(s["confusion"].get((g, p), 0)) for p in STATUSES) + " |")
    out += ["", "### Reasons", "", "| reason | pipeline | label | both |", "|---|---|---|---|"]
    out += [f"| {k} | {v['predicted']} | {v['labeled']} | {v['both']} |" for k, v in s["reasons"].items()] or ["| none | | | |"]
    routes = Counter(r.get("route") for r in ok)
    lat = [r["latency_s"] for r in ok]
    cost = sum(r.get("cost_usd", 0) for r in ok)
    out += ["", "## Run", "",
            f"- Routes: {dict(routes)}",
            f"- Cost: ${cost:.2f} total, ${cost / max(len(ok), 1):.3f} per page",
            f"- Latency per page: median {statistics.median(lat):.1f}s, max {max(lat):.1f}s" if lat else "- Latency: n/a",
            f"- Pipeline statuses: {dict(Counter(r['verdict']['status'] for r in ok))}", ""]
    out += ["## Disagreements", "", "| page | type | route | label | pipeline | pipeline reasons | rationale |",
            "|---|---|---|---|---|---|---|"]
    for r, g in s["pairs"]:
        v = r["verdict"]
        if v["status"] == g["status"]:
            continue
        d = inventory.get(r["page_id"], {})
        why = (v.get("rationale") or "").replace("|", "/").replace("\n", " ")[:220]
        out.append(f"| [{d.get('title', r['page_id'])}]({d.get('url', '')}) | {r['type']['primary']} | {r['route']} "
                   f"| {g['status']} | {v['status']} | {', '.join(v['micro'] + v['macro'])} | {why} |")
    errors = [r for r in records if r.get("error")]
    if errors:
        out += ["", "## Errors", ""] + [f"- {r['page_id']}: {r['error']}" for r in errors]
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description="Score a rot run against the labels.")
    ap.add_argument("run_dir", type=Path)
    args = ap.parse_args()
    latest = {r["page_id"]: r for r in map(json.loads, (args.run_dir / "results.jsonl").read_text().splitlines())}
    labels = json.loads(labels_path().read_text())["labels"]
    inventory = {d["id"]: d for d in map(json.loads, Path("inventory.jsonl").read_text().splitlines())}
    report = render(args.run_dir, list(latest.values()), labels, inventory)
    (args.run_dir / "report.md").write_text(report, encoding="utf-8")
    print(f"wrote {args.run_dir / 'report.md'}")


if __name__ == "__main__":
    main()
