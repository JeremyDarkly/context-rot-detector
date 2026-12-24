"""Run the rot graph over pages: Jev types each page, then rot-graph judges it.

One graph run per page, a few pages at a time. Writes one JSON line per page to
runs/rot/<run id>/results.jsonl and a readable proposals.md beside it (both
gitignored: they hold internal page titles). Nothing is written to Confluence.
Usage:
    uv run rot-run --labeled            # every page with a rot label
    uv run rot-run --pages ID,ID        # chosen pages
    uv run rot-run --limit 10 --seed 1  # a random sample
    uv run rot-run --labeled --glean-cache  # add cached Glean evidence to the purpose check
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import find_dotenv, load_dotenv

from .. import secrets
from ..corpus import glean_cache
from ..corpus.confluence_related import family, related_pages
from ..corpus.public_docs import PublicDocs
from ..labeling.store import load_taxonomy
from ..sources.confluence import COLLEAGUE_ACCOUNT_IDS, ConfluenceSource
from ..storage import parse
from .nodes import GRAPH_KEY
from .judges import judge_summary
from .page_types import JEV_KEY, load_types, page_input, parse_jev
from .walker import WalkState, walk

BODIES = Path("runs/cache/bodies")
RUNS = Path("runs/rot")
PAGE_CONCURRENCY = 3

# USD per token (input, output), from the LaunchDarkly model catalog.
COST = {
    "us.anthropic.claude-haiku-5-5": (1.1e-7, 5.5e-7),
    "us.anthropic.claude-sonnet-5-5": (2.2e-6, 1.1e-5),
    "us.anthropic.claude-sonnet-5-6": (2.2e-6, 1.1e-5),
    "us.anthropic.claude-opus-5-6": (4.4e-6, 2.2e-5),
    "jev": (2.1e-8, 0.0),
}


def labels_path() -> Path:
    return Path(os.environ.get("ROT_DATA_DIR", Path.home() / "context-rot-data")) / "labels.json"


def age_days(iso: str | None, now: datetime) -> int | None:
    if not iso:
        return None
    return (now - datetime.fromisoformat(iso.replace("Z", "+00:00"))).days


class Pipeline:
    """Builds each node's input from the page, the corpus and earlier nodes' results."""

    def __init__(self, confluence: ConfluenceSource, docs: PublicDocs, lifecycles: dict[str, str],
                 glean: bool = False) -> None:
        self.confluence = confluence
        self.glean = glean
        self.docs = docs
        self.lifecycles = lifecycles
        self.today = datetime.now(UTC)

    def header(self, s: WalkState) -> str:
        d, t = s.data["doc"], s.data["type"]
        return (
            f"Today: {self.today.date().isoformat()}\n"
            f"Page type: {t['primary']} (lifecycle: {t['lifecycle']}, typing confidence {t['confidence']:.2f})\n"
            f"Created: {d.get('created')} ({age_days(d.get('created'), self.today)} days ago)\n"
            f"Last modified: {d.get('last_modified')} ({age_days(d.get('last_modified'), self.today)} days ago)\n"
            f"Owner: {'me' if s.data['mine'] else 'a colleague'}\n"
            f"Words: {s.data['parsed']['counts']['words']}\n"
        )

    async def build_input(self, key: str, s: WalkState) -> str:
        page = s.data["page_text"]
        if key == "rot-triage":
            return f"{self.header(s)}\n{page[:2500]}"
        if key == "rot-claims":
            return f"{self.header(s)}\n{page}"
        if key == "rot-verify":
            claims = (s.parsed("rot-claims") or {}).get("claims") or []

            def gather() -> list[dict]:
                return [{**c, "evidence": self.docs.evidence(f'{c.get("query", "")} {c.get("claim", "")}', k=3)}
                        for c in claims[:8]]

            checked = await asyncio.to_thread(gather)
            s.data["evidence"] = checked
            return "Claims, each with passages from the current public docs:\n\n" + json.dumps(checked, indent=1)
        if key == "rot-purpose":
            headings = s.data["parsed"]["headings"][:10]
            candidates, fam = await asyncio.gather(
                asyncio.to_thread(related_pages, self.confluence, s.data["doc"], headings),
                asyncio.to_thread(family, self.confluence, s.data["doc"]["id"]))
            where = "a site-wide search"
            if self.glean:
                candidates = candidates + glean_cache.candidates(s.data["doc"])
                where = ("a site-wide Confluence search, then other company sources (Slack, Jira, Gong, Drive, "
                         "the public docs and others; each marked with its source) changed after this page")
            s.data["candidates"], s.data["family"] = candidates, fam
            return (f"{self.header(s)}\n{page[:6000]}\n\nThe page's family (parent, most recently changed siblings, "
                    f"children), each with the start of its text:\n{json.dumps(fam, indent=1)}"
                    f"\n\nCandidate pages from {where}:\n{json.dumps(candidates, indent=1)}")
        if key == "rot-score":
            parts = {"triage": s.parsed("rot-triage"),
                     "claim_checks": (s.parsed("rot-verify") or {}).get("checks"),
                     "purpose_check": s.parsed("rot-purpose"),
                     "candidate_pages": [{k: c[k] for k in ("source", "title", "newer", "last_modified") if k in c}
                                         for c in s.data.get("candidates") or []] or None}
            # The top of the page is where status banners ("paused", "no longer the source of truth") sit.
            return (f"{self.header(s)}\nTop of the page:\n{page[:1500]}\n\nChecks:\n"
                    + json.dumps({k: v for k, v in parts.items() if v is not None}, indent=1))
        if key == "rot-recommend":
            return f"{self.header(s)}\nVerdict:\n{json.dumps(s.parsed('rot-score'), indent=1)}"
        raise KeyError(f"no input builder for node {key}")


def cost_of(model: str, inp: int, out: int) -> float:
    ci, co = COST.get(model, (0.0, 0.0))
    return inp * ci + out * co


def verdict(state: WalkState) -> dict[str, Any]:
    score = state.parsed("rot-score") or {}
    rec = state.parsed("rot-recommend") or {}
    return {
        "status": score.get("status"),
        "micro": score.get("micro") or [],
        "macro": score.get("macro") or [],
        "superseded_by": score.get("superseded_by") or "",
        "confidence": score.get("confidence"),
        "rationale": score.get("rationale"),
        "recommendation": rec.get("recommendation"),
        "flag_owner": rec.get("flag_owner"),
        "summary": rec.get("summary"),
    }


def write_proposals(path: Path, records: list[dict], docs: dict[str, dict]) -> None:
    order = {"stale": 0, "partly-stale": 1, "unsure": 2, "current": 3, None: 4}
    lines = ["# Rot proposals", "", "Nothing has been changed. Each line is a proposal for review.", ""]
    for r in sorted(records, key=lambda r: (order.get((r.get("verdict") or {}).get("status"), 4), r["page_id"])):
        d = docs[r["page_id"]]
        if r.get("error"):
            lines += [f"- **error** [{d['title']}]({d['url']}): {r['error']}"]
            continue
        v = r["verdict"]
        reasons = ", ".join(v["micro"] + v["macro"]) or "no reasons"
        who = "flag to owner" if v.get("flag_owner") else ("mine" if r["mine"] else "colleague's")
        lines += [f"- **{v['status']} → {v['recommendation']}** ({who}) [{d['title']}]({d['url']})"
                  f" · {r['type']['primary']} · {reasons}", f"  {v.get('summary') or ''}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def run(args: argparse.Namespace) -> Path:
    load_dotenv(find_dotenv(usecwd=True))
    os.environ.setdefault("TYPESAFE_API_KEY", secrets.get(secrets.TYPESAFE_API_KEY))
    from launchdarkly_ai_server import config, init_client, resolve_graph, shutdown
    from launchdarkly_ai_typesafe import create_typesafe_handler

    from ..llm import bedrock_handlers

    inventory = {d["id"]: d for d in map(json.loads, Path("inventory.jsonl").read_text().splitlines())}
    if args.pages:
        ids = args.pages.split(",")
    elif args.labeled:
        labels = json.loads(labels_path().read_text())["labels"]
        ids = sorted(k for k, v in labels.items() if v.get("rot") and k in inventory)
    else:
        ids = sorted(inventory)
    if args.limit:
        ids = random.Random(args.seed).sample(ids, min(args.limit, len(ids)))
    missing = [i for i in ids if i not in inventory]
    if missing:
        raise SystemExit(f"not in inventory.jsonl: {missing}")

    run_id = args.run_id or datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = RUNS / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "results.jsonl"
    done = set()
    if results_path.exists():
        done = {r["page_id"] for r in map(json.loads, results_path.read_text().splitlines()) if not r.get("error")}

    types, taxonomy_version = load_types()
    _, tax = load_taxonomy(Path("docs/taxonomy.md"))
    lifecycles = {t.key: t.lifecycle for t in tax}
    confluence = ConfluenceSource.from_env()
    pipeline = Pipeline(confluence, PublicDocs(), lifecycles, glean=args.glean_cache)

    await init_client({"sdkKey": secrets.get(secrets.LD_SDK_KEY)})
    handlers = bedrock_handlers()
    jev = config(key=JEV_KEY, handler=create_typesafe_handler())
    ctx = {"kind": "user", "key": "rot-run"}
    graph = await resolve_graph(GRAPH_KEY, context=ctx, handlers=handlers)
    if not graph.enabled:
        await shutdown()
        raise SystemExit(f"{GRAPH_KEY} is disabled or missing in AgentControl; run rot-setup")

    sem = asyncio.Semaphore(PAGE_CONCURRENCY)
    lock = asyncio.Lock()
    records: list[dict] = []

    async def one(page_id: str) -> None:
        doc = inventory[page_id]
        rec: dict[str, Any] = {"page_id": page_id, "run_id": run_id, "graph": GRAPH_KEY,
                               "taxonomy": taxonomy_version, "ts": time.time(),
                               "mine": doc.get("creator_id") not in COLLEAGUE_ACCOUNT_IDS}
        async with sem:
            t0 = time.monotonic()
            try:
                cache = BODIES / f"{page_id}.json"
                if cache.exists() and json.loads(cache.read_text()).get("version") == doc["version"]:
                    body = json.loads(cache.read_text())["body"]
                else:
                    c = await asyncio.to_thread(confluence.get_content, page_id)
                    BODIES.mkdir(parents=True, exist_ok=True)
                    cache.write_text(json.dumps({"id": c.id, "version": c.version, "body": c.body}))
                    body = c.body
                text = page_input(doc, body)
                jr = await jev.invoke(text, ctx)
                typed = parse_jev(jr.response if isinstance(jr.response, str) else str(jr.response), types)
                typed["lifecycle"] = lifecycles.get(typed["primary"], "other")
                rec["type"] = typed
                data = {"doc": doc, "page_text": text, "parsed": parse(body), "type": typed, "mine": rec["mine"]}
                state = await walk(graph, pipeline.build_input, data)
                rec["route"] = (state.parsed("rot-triage") or {}).get("route")
                rec["nodes"] = {k: {"parsed": r.parsed, "model": r.model, "usage": r.usage,
                                    "latency_s": r.latency_s, "judges": judge_summary(r.judge_results)}
                                for k, r in state.results.items()}
                rec["evidence"] = data.get("evidence")
                rec["candidates"] = [{k: c[k] for k in ("source", "id", "title", "newer", "last_modified") if k in c}
                                     for c in data.get("candidates") or []]
                fam = data.get("family") or {}
                rec["family"] = {"parent": (fam.get("parent") or {}).get("id"),
                                 "siblings": len(fam.get("siblings") or []), "children": len(fam.get("children") or [])}
                rec["verdict"] = verdict(state)
                cost = cost_of("jev", jr.usage.input, 0)
                cost += sum(cost_of(r.model, r.usage["input"], r.usage["output"]) for r in state.results.values())
                rec["cost_usd"] = round(cost, 5)
            except Exception as e:  # record and keep going; errored pages are retried on a rerun with --run-id
                rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"
            rec["latency_s"] = round(time.monotonic() - t0, 2)
        async with lock:
            records.append(rec)
            with results_path.open("a") as f:
                f.write(json.dumps(rec) + "\n")
            v = rec.get("verdict") or {}
            print(f"  [{len(records)}/{len(todo)}] {page_id}: "
                  + (rec["error"][:120] if rec.get("error") else
                     f"{rec['route']} -> {v.get('status')} / {v.get('recommendation')}  ${rec['cost_usd']:.3f}"),
                  flush=True)

    todo = [i for i in ids if i not in done]
    print(f"run {run_id}: {len(todo)} pages ({len(done)} already done)")
    try:
        await asyncio.gather(*(one(i) for i in todo))
    finally:
        await shutdown()
    all_records = [r for r in map(json.loads, results_path.read_text().splitlines())]
    latest = {r["page_id"]: r for r in all_records}  # a rerun's line replaces an errored one
    write_proposals(out_dir / "proposals.md", list(latest.values()), inventory)
    total = sum(r.get("cost_usd", 0) for r in latest.values())
    errors = sum(1 for r in latest.values() if r.get("error"))
    print(f"done: {len(latest)} pages, {errors} errors, ${total:.2f}  ->  {out_dir}")
    return out_dir


def main() -> None:
    ap = argparse.ArgumentParser(description="Run rot-graph over pages.")
    ap.add_argument("--pages", default="", help="comma-separated page ids")
    ap.add_argument("--labeled", action="store_true", help="only pages with a rot label")
    ap.add_argument("--limit", type=int, default=0, help="random sample of this many")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--run-id", default="", help="resume or extend an existing run")
    ap.add_argument("--glean-cache", action="store_true",
                    help="add cached Glean hits (ROT_DATA_DIR/evidence/glean) to the purpose check's candidates")
    asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    main()
