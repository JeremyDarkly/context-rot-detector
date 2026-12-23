"""Classify a few cached pages through the jev-judge-test config via the AI SDK.

Keys come from the Keychain into this process only; nothing is printed.
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

sys.path.insert(0, "experiments")
from cluster_pages import parse  # noqa: E402

load_dotenv(find_dotenv(usecwd=True))
from context_rot import secrets  # noqa: E402

os.environ["TYPESAFE_API_KEY"] = secrets.get(secrets.TYPESAFE_API_KEY)
SDK_KEY = secrets.get(secrets.LD_SDK_KEY)

from launchdarkly_ai_server import config, init_client, shutdown  # noqa: E402
from launchdarkly_ai_typesafe import create_typesafe_handler  # noqa: E402

# Usage: jev_routing_test_run.py CONFIG_KEY PAGE_ID [PAGE_ID ...]  (ids from inventory.jsonl)
KEY = sys.argv[1]
PAGE_IDS = sys.argv[2:]


def page_input(doc: dict, body: str, max_chars: int = 8000) -> str:
    p = parse(body)
    return (
        f"Title: {doc['title']}\nSpace: {doc['container_name']}\n"
        f"Headings: {' | '.join(p['headings'][:30])}\n"
        f"Macros: {', '.join(sorted(set(p['macros'])))}\n\n{p['text'][:max_chars]}"
    )


async def main():
    await init_client({"sdkKey": SDK_KEY})
    docs = {json.loads(l)["id"]: json.loads(l) for l in Path("inventory.jsonl").read_text().splitlines()}
    instance = config(key=KEY, handler=create_typesafe_handler())
    ctx = {"kind": "user", "key": "context-rot-bot-local"}
    try:
        for page_id in PAGE_IDS:
            doc = docs[page_id]
            title = doc["title"]
            body = json.loads(Path(f"runs/cache/bodies/{doc['id']}.json").read_text())["body"]
            t = time.monotonic()
            try:
                result = await instance.invoke(page_input(doc, body), ctx)
            except Exception as e:  # report the failure shape; this is the point of the test
                print(f"\n{title}\n  ERROR {type(e).__name__}: {str(e)[:500]}")
                continue
            print(f"\n{title}  ({time.monotonic() - t:.2f}s)")
            resp = getattr(result, "response", result)
            print("  response:", str(resp)[:700])
            for attr in ("usage", "judge_results", "metrics"):
                if getattr(result, attr, None) is not None:
                    print(f"  {attr}:", str(getattr(result, attr))[:300])
    finally:
        await shutdown()


asyncio.run(main())
