"""Create the rot judges in AgentControl and attach the verify judge to rot-verify.

Run after `rot-setup` (it needs the `rot-rubric` snippet and the rot-verify
config). Idempotent: missing judges are created; existing judge variations are
left alone except that the verdict judge's rubric reference moves to the latest
snippet version, unless --overwrite is passed. Usage:
    uv run rot-judge-setup [--overwrite] [--sampling 1.0]
"""

from __future__ import annotations

import argparse
import re

from ..ld_api import ENV, PROJECT, check, client
from .judges import JUDGED_NODE, JUDGES, VERIFY_JUDGE, criteria
from .nodes import RUBRIC_SNIPPET
from .setup import SEMANTIC_PATCH, variation_ids

BASE = f"/projects/{PROJECT}/ai-configs"
VKEY = "v1"


def newest(entry: dict) -> dict:
    """A variation GET returns {"items": [one per version]}; the newest one."""
    return max(entry.get("items") or [entry], key=lambda v: v.get("version", 0))


def rubric_ref(c) -> str:
    s = check(c.get(f"{BASE}/prompt-snippets/{RUBRIC_SNIPPET}"))
    return f"{{{{snippet.{RUBRIC_SNIPPET}#{s['version']}}}}}"


def sync_judge(c, key: str, spec: dict, ref: str, overwrite: bool) -> None:
    if c.get(f"{BASE}/{key}").status_code == 404:
        check(c.post(BASE, json={"key": key, "name": spec["name"], "mode": "judge",
                                 "evaluationMetricKey": f"$ld:ai:judge:{key}", "isInverted": False,
                                 "description": "Judge on rot-graph. Created by rot-judge-setup.",
                                 "tags": ["rot-graph", "judge"]}))
        print(f"created judge {key}")
    body = {
        "name": spec["model"],
        "modelConfigKey": f"Bedrock.{spec['model']}",
        "model": {"modelName": spec["model"], "parameters": {"maxTokens": spec["max_tokens"]}},
        "messages": [{"role": "system", "content": criteria(key, ref)}],
    }
    r = c.get(f"{BASE}/{key}/variations/{VKEY}")
    if r.status_code == 404:
        check(c.post(f"{BASE}/{key}/variations", json={"key": VKEY, **body}))
        print(f"  created variation {VKEY}")
    elif overwrite:
        check(r)
        check(c.patch(f"{BASE}/{key}/variations/{VKEY}", json=body))
        print(f"  overwrote variation {VKEY}")
    else:
        msgs = newest(check(r)).get("messages") or []
        pattern = rf"\{{\{{snippet\.{RUBRIC_SNIPPET}#\d+\}}\}}"
        bumped = [{**m, "content": re.sub(pattern, ref, m["content"])} for m in msgs]
        if bumped != msgs:
            check(c.patch(f"{BASE}/{key}/variations/{VKEY}", json={"messages": bumped}))
            print(f"  variation {VKEY}: rubric reference moved to {ref}")
        else:
            print(f"  variation {VKEY} exists; left alone")
    tgt = check(c.get(f"{BASE}/{key}/targeting"))
    check(c.patch(f"{BASE}/{key}/targeting", headers=SEMANTIC_PATCH, json={
        "environmentKey": ENV,
        "instructions": [{"kind": "updateFallthroughVariationOrRollout", "variationId": variation_ids(tgt)[VKEY]}],
    }))


def attach(c, node_key: str, judge_key: str, rate: float) -> None:
    """Attach a judge to the node's v1 variation, keeping any other judges already there."""
    current = newest(check(c.get(f"{BASE}/{node_key}/variations/{VKEY}")))
    # The REST API names a judge `judgeConfigKey`; the evaluated config the SDK reads calls it `key`.
    judges = [{"judgeConfigKey": j.get("judgeConfigKey") or j["key"], "samplingRate": j["samplingRate"]}
              for j in (current.get("judgeConfiguration") or {}).get("judges") or []
              if (j.get("judgeConfigKey") or j.get("key")) != judge_key]
    judges.append({"judgeConfigKey": judge_key, "samplingRate": rate})
    check(c.patch(f"{BASE}/{node_key}/variations/{VKEY}", json={"judgeConfiguration": {"judges": judges}}))
    after = newest(check(c.get(f"{BASE}/{node_key}/variations/{VKEY}")))
    attached = {j.get("judgeConfigKey") or j.get("key"): j.get("samplingRate") for j in (after.get("judgeConfiguration") or {}).get("judges") or []}
    if judge_key not in attached:
        raise SystemExit(f"{node_key}/{VKEY}: the PATCH succeeded but {judge_key} is not attached")
    print(f"{node_key}/{VKEY}: judges {attached}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--overwrite", action="store_true", help="replace existing judge variations with judges.py")
    ap.add_argument("--sampling", type=float, default=1.0, help="share of rot-verify calls the judge grades")
    args = ap.parse_args()
    with client() as c:
        ref = rubric_ref(c)
        for key, spec in JUDGES.items():
            sync_judge(c, key, spec, ref, args.overwrite)
        attach(c, JUDGED_NODE, VERIFY_JUDGE, args.sampling)


if __name__ == "__main__":
    main()
