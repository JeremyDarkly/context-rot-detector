"""Run the page-type pilot: every page through Jev and the three Bedrock variations,
all fetched from AgentControl through the LaunchDarkly AI SDK.

Appends one JSON line per (page, model) to runs/type_pilot/predictions-<taxonomy version>.jsonl and skips
pairs already there, so an interrupted run resumes. Usage:
    uv run --group experiments python experiments/type_pilot_run.py [--models jev,haiku] [--pages ID,ID] [--limit N]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

sys.path.insert(0, "experiments")
load_dotenv(find_dotenv(usecwd=True))

from context_rot import secrets  # noqa: E402
from type_pilot_common import (  # noqa: E402
    JEV_KEY, LLM_KEY, LLM_MODELS, MODELS, SNIPPET_KEY,
    create_bedrock_handler, page_input, parse_jev, parse_llm, parse_snippet_types,
)

os.environ["TYPESAFE_API_KEY"] = secrets.get(secrets.TYPESAFE_API_KEY)
SDK_KEY = secrets.get(secrets.LD_SDK_KEY)

from launchdarkly_ai_server import config, init_client, shutdown  # noqa: E402
from launchdarkly_ai_typesafe import create_typesafe_handler  # noqa: E402

CONCURRENCY = {"jev": 8, "haiku": 6, "sonnet": 4, "opus": 3}


def load_types() -> tuple[dict[str, str], int]:
    from ld_api import PROJECT, check, client
    with client() as c:
        snippet = check(c.get(f"/projects/{PROJECT}/ai-configs/prompt-snippets/{SNIPPET_KEY}"))
    return parse_snippet_types(snippet["text"]), snippet["version"]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=",".join(MODELS))
    ap.add_argument("--pages", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="", help="default: runs/type_pilot/predictions-v<snippet version>.jsonl")
    args = ap.parse_args()
    models = args.models.split(",")

    types, version = load_types()
    OUT = Path(args.out or f"runs/type_pilot/predictions-v{version}.jsonl")
    docs = [json.loads(l) for l in Path("inventory.jsonl").read_text().splitlines()]
    if args.pages:
        want = args.pages.split(",")
        docs = [d for d in docs if d["id"] in want]
    if args.limit:
        docs = docs[: args.limit]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if OUT.exists():
        for line in OUT.read_text().splitlines():
            r = json.loads(line)
            if not r.get("error"):
                done.add((r["page_id"], r["model"]))

    await init_client({"sdkKey": SDK_KEY})
    jev = config(key=JEV_KEY, handler=create_typesafe_handler())
    llm = config(key=LLM_KEY, handler=create_bedrock_handler())
    sems = {m: asyncio.Semaphore(CONCURRENCY[m]) for m in models}
    lock = asyncio.Lock()
    counts = {"ok": 0, "error": 0, "skipped": 0}

    async def one(doc: dict, model: str) -> None:
        if (doc["id"], model) in done:
            counts["skipped"] += 1
            return
        body = json.loads(Path(f"runs/cache/bodies/{doc['id']}.json").read_text())["body"]
        text = page_input(doc, body)
        ctx = {"kind": "user", "key": f"type-pilot-{model}", "model": model}
        rec = {"page_id": doc["id"], "model": model, "taxonomy": version, "ts": time.time()}
        async with sems[model]:
            t = time.monotonic()
            try:
                res = await (jev if model == "jev" else llm).invoke(text, ctx)
                rec["latency_s"] = round(time.monotonic() - t, 3)
                out = res.response if isinstance(res.response, str) else str(res.response)
                rec.update(parse_jev(out, types) if model == "jev" else parse_llm(out, types))
                rec["input_tokens"], rec["output_tokens"] = res.usage.input, res.usage.output
                rec["raw"] = out[:400]
                counts["ok"] += 1
            except Exception as e:  # keep going; errored pairs are retried on the next run
                rec["latency_s"] = round(time.monotonic() - t, 3)
                rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"
                counts["error"] += 1
        async with lock:
            with OUT.open("a") as f:
                f.write(json.dumps(rec) + "\n")
            n = sum(counts.values())
            if n % 50 == 0:
                print(f"  {n} done ({counts})", flush=True)

    try:
        await asyncio.gather(*(one(d, m) for d in docs for m in models))
    finally:
        await shutdown()
    print(f"finished: {counts}  ->  {OUT}")


if __name__ == "__main__":
    asyncio.run(main())
