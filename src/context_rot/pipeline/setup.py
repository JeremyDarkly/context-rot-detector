"""Create the rot graph in AgentControl: the rubric snippet, six agent configs and the graph.

Idempotent. The rubric snippet gets a new version when docs/rubric.md changes.
Existing variations are left alone (AgentControl is the source of truth once
they exist) unless --overwrite is passed. Usage:
    uv run rot-setup [--overwrite [NODE,NODE]]
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from ..ld_api import ENV, PROJECT, check, client
from .nodes import EDGES, GRAPH_KEY, NODES, ROOT, RUBRIC_REF, RUBRIC_SNIPPET

RUBRIC_DOC = Path("docs/rubric.md")
SEMANTIC_PATCH = {"Content-Type": "application/json; domain-model=launchdarkly.semanticpatch"}


def rubric_text(path: Path = RUBRIC_DOC) -> tuple[str, str]:
    doc = path.read_text(encoding="utf-8")
    version = re.search(r"\*\*Version:\*\*\s*(v\d+)", doc)
    block = re.search(r"```rubric\n(.*?)\n```", doc, re.S)
    if not version or not block:
        raise SystemExit(f"{path}: needs a **Version:** line and a ```rubric block")
    return version.group(1), block.group(1).strip()


def sync_snippet(c, doc_version: str, text: str) -> int:
    path = f"/projects/{PROJECT}/ai-configs/prompt-snippets"
    r = c.get(f"{path}/{RUBRIC_SNIPPET}")
    if r.status_code == 404:
        s = check(c.post(path, json={"key": RUBRIC_SNIPPET, "name": f"Rot rubric {doc_version}",
                                     "text": text, "tags": ["rubric", doc_version],
                                     "description": "Read by rot-score. Source: docs/rubric.md"}))
        print(f"created snippet {RUBRIC_SNIPPET} v{s['version']}")
        return s["version"]
    s = check(r)
    if s["text"].strip() == text:
        print(f"snippet {RUBRIC_SNIPPET} v{s['version']} is up to date")
        return s["version"]
    s = check(c.patch(f"{path}/{RUBRIC_SNIPPET}", json={"text": text, "name": f"Rot rubric {doc_version}",
                                                        "tags": ["rubric", doc_version]}))
    print(f"updated snippet {RUBRIC_SNIPPET} to v{s['version']}")
    return s["version"]


def variation_ids(targeting: dict) -> dict[str, str]:
    return {v["value"]["_ldMeta"]["variationKey"]: v["_id"]
            for v in targeting["variations"] if "variationKey" in v["value"].get("_ldMeta", {})}


def sync_node(c, key: str, spec: dict, rubric_version: int, overwrite: bool) -> None:
    base = f"/projects/{PROJECT}/ai-configs"
    if c.get(f"{base}/{key}").status_code == 404:
        check(c.post(base, json={"key": key, "name": spec["name"], "mode": "agent",
                                 "description": "Node of rot-graph. Created by rot-setup.",
                                 "tags": ["rot-graph"]}))
        print(f"created config {key}")
    vkey = "v1"
    body = {
        "name": spec["model"],
        "modelConfigKey": f"Bedrock.{spec['model']}",
        "model": {"modelName": spec["model"], "parameters": {"maxTokens": spec["max_tokens"]}},
        "instructions": spec["instructions"].replace(RUBRIC_REF, f"{{{{snippet.{RUBRIC_SNIPPET}#{rubric_version}}}}}"),
    }
    r = c.get(f"{base}/{key}/variations/{vkey}")
    if r.status_code == 404:
        check(c.post(f"{base}/{key}/variations", json={"key": vkey, **body}))
        print(f"  created variation {vkey}")
    elif overwrite:
        check(r)
        check(c.patch(f"{base}/{key}/variations/{vkey}", json=body))
        print(f"  overwrote variation {vkey}")
    else:
        # Keep any edits made in AgentControl; only move the rubric reference to the latest version.
        current = check(r)
        # GET returns {"items": [one entry per version]}; edit from the newest.
        current = max(current.get("items") or [current], key=lambda v: v.get("version", 0))
        ins = current.get("instructions") or ""
        bumped = re.sub(rf"\{{\{{snippet\.{RUBRIC_SNIPPET}#\d+\}}\}}",
                        f"{{{{snippet.{RUBRIC_SNIPPET}#{rubric_version}}}}}", ins)
        if bumped != ins:
            check(c.patch(f"{base}/{key}/variations/{vkey}", json={"instructions": bumped}))
            print(f"  variation {vkey}: rubric reference moved to #{rubric_version}")
        else:
            print(f"  variation {vkey} exists; left alone")
    tgt = check(c.get(f"{base}/{key}/targeting"))
    check(c.patch(f"{base}/{key}/targeting", headers=SEMANTIC_PATCH, json={
        "environmentKey": ENV,
        "instructions": [{"kind": "updateFallthroughVariationOrRollout", "variationId": variation_ids(tgt)[vkey]}],
    }))


def sync_graph(c) -> None:
    body = {
        "name": "Rot graph",
        "description": "Per-page staleness check. Routing is in each edge's handoff JSON and is matched in code.",
        "rootConfigKey": ROOT,
        "edges": [{"key": f"{s}--{t}", "sourceConfig": s, "targetConfig": t, "handoff": h} for s, t, h in EDGES],
    }
    path = f"/projects/{PROJECT}/agent-graphs"
    r = c.get(f"{path}/{GRAPH_KEY}")
    if r.status_code == 404:
        check(c.post(path, json={"key": GRAPH_KEY, **body}))
        print(f"created graph {GRAPH_KEY}")
    else:
        check(r)
        check(c.patch(f"{path}/{GRAPH_KEY}", json=body))
        print(f"updated graph {GRAPH_KEY}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--overwrite", nargs="?", const="all", default="",
                    help="replace existing node variations with nodes.py: all of them, or a comma-separated list")
    args = ap.parse_args()
    doc_version, text = rubric_text()
    with client() as c:
        rubric_version = sync_snippet(c, doc_version, text)
        for key, spec in NODES.items():
            overwrite = args.overwrite == "all" or key in args.overwrite.split(",")
            sync_node(c, key, spec, rubric_version, overwrite)
        sync_graph(c)


if __name__ == "__main__":
    main()
