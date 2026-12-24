"""Create (or refresh) the two AgentControl configs for the page-type pilot.

- page-type-jev  (judge mode): TypeSafe Jev, one `page-type` choice classifier whose
  options are synced from the `page-taxonomy` snippet.
- page-type-llm  (completion mode): one variation per Bedrock model, each reading the
  snippet by reference. Targeting serves a variation by the context attribute `model`.

Idempotent: re-running updates variations in place. Usage:
    uv run --group experiments python experiments/type_pilot_setup.py
"""

from __future__ import annotations

import sys

sys.path.insert(0, "experiments")
from ld_api import ENV, PROJECT, check, client  # noqa: E402
from type_pilot_common import (  # noqa: E402
    JEV_KEY,
    LLM_KEY,
    LLM_MODELS,
    SNIPPET_KEY,
    parse_snippet_types,
)

LLM_SYSTEM = """You classify Confluence pages by type.

{{snippet.%s#%d}}

Reply with JSON only, no prose and no code fence:
{"primary": "<type key>", "secondary": ["<type key>", ...], "confidence": <number 0-1>}
Use only the type keys above. "secondary" may be empty. "confidence" is how likely your primary is right."""

JEV_INSTRUCTIONS = (  # taxonomy v3; keep in step with docs/taxonomy.md
    "What is this Confluence page FOR, not what it is about? Pick the one primary type. "
    "A meeting with decisions in it is still meeting notes, and so is each dated instance of a recurring review. "
    "A page that is mostly links is a hub. Use-case and positioning write-ups are enablement. "
    "A pitch or vision doc is an opinion unless it specifies what to build. "
    "A situation assessment or an investigation is research, even with a recommendation. "
    "An unfilled or empty page is a template."
)


def variation_ids(targeting: dict) -> dict[str, str]:
    return {v["value"]["_ldMeta"]["variationKey"]: v["_id"]
            for v in targeting["variations"] if "variationKey" in v["value"].get("_ldMeta", {})}


def upsert_config(c, key: str, body: dict) -> None:
    r = c.get(f"/projects/{PROJECT}/ai-configs/{key}")
    if r.status_code == 404:
        check(c.post(f"/projects/{PROJECT}/ai-configs", json={"key": key, **body}))
        print(f"created config {key}")
    else:
        check(r)
        print(f"config {key} exists")


def upsert_variation(c, config_key: str, body: dict) -> None:
    path = f"/projects/{PROJECT}/ai-configs/{config_key}/variations"
    r = c.get(f"{path}/{body['key']}")
    if r.status_code == 404:
        check(c.post(path, json=body))
        print(f"  created variation {body['key']}")
    else:
        check(r)
        check(c.patch(f"{path}/{body['key']}", json={k: v for k, v in body.items() if k != "key"}))
        print(f"  updated variation {body['key']}")


def main() -> None:
    with client() as c:
        snippet = check(c.get(f"/projects/{PROJECT}/ai-configs/prompt-snippets/{SNIPPET_KEY}"))
        types = parse_snippet_types(snippet["text"])
        print(f"snippet {SNIPPET_KEY} v{snippet['version']}: {len(types)} types")

        upsert_config(c, JEV_KEY, {
            "name": "Page type: Jev",
            "mode": "judge",
            "evaluationMetricKey": f"$ld:ai:judge:{JEV_KEY}",
            "isInverted": False,
            "description": f"Page-type classifier on TypeSafe Jev. Options synced from snippet {SNIPPET_KEY}.",
            "tags": ["page-type", "pilot"],
        })
        upsert_variation(c, JEV_KEY, {
            "key": "jev",
            "name": f"Jev 1.16, taxonomy v{snippet['version']}",
            "modelConfigKey": "TypeSafe.jev-1.16.0",
            "model": {"modelName": "jev-1.16.0", "parameters": {}},
            "classifiers": [{
                "key": "page-type", "type": "enum",
                "instructions": JEV_INSTRUCTIONS,
                "criteria": types,
            }],
        })

        upsert_config(c, LLM_KEY, {
            "name": "Page type: LLM",
            "mode": "completion",
            "description": f"Page-type classifier on Bedrock. Reads snippet {SNIPPET_KEY} by reference.",
            "tags": ["page-type", "pilot"],
        })
        system = LLM_SYSTEM % (SNIPPET_KEY, snippet["version"])
        for vkey, model_id in LLM_MODELS.items():
            upsert_variation(c, LLM_KEY, {
                "key": vkey,
                "name": model_id,
                "modelConfigKey": f"Bedrock.{model_id}",
                "model": {"modelName": model_id, "parameters": {"maxTokens": 2000}},
                "messages": [{"role": "system", "content": system}],
            })

        # Serve each variation to contexts whose `model` attribute names it; haiku by default.
        tgt = check(c.get(f"/projects/{PROJECT}/ai-configs/{LLM_KEY}/targeting"))
        ids = variation_ids(tgt)
        check(c.patch(
            f"/projects/{PROJECT}/ai-configs/{LLM_KEY}/targeting",
            headers={"Content-Type": "application/json; domain-model=launchdarkly.semanticpatch"},
            json={
                "environmentKey": ENV,
                "comment": "page-type pilot: pick the model by context attribute",
                "instructions": [
                    {"kind": "replaceRules", "rules": [
                        {"description": f"model = {vkey}", "variationId": ids[vkey], "clauses": [
                            {"contextKind": "user", "attribute": "model", "op": "in",
                             "negate": False, "values": [vkey]}]}
                        for vkey in LLM_MODELS
                    ]},
                    {"kind": "updateFallthroughVariationOrRollout", "variationId": ids["haiku"]},
                ],
            },
        ))
        print(f"targeting on {ENV}: one rule per model, fallthrough haiku")

        # The judge config serves its one variation by default.
        jt = check(c.get(f"/projects/{PROJECT}/ai-configs/{JEV_KEY}/targeting"))
        jid = variation_ids(jt)["jev"]
        check(c.patch(
            f"/projects/{PROJECT}/ai-configs/{JEV_KEY}/targeting",
            headers={"Content-Type": "application/json; domain-model=launchdarkly.semanticpatch"},
            json={"environmentKey": ENV, "instructions": [
                {"kind": "updateFallthroughVariationOrRollout", "variationId": jid}]},
        ))
        print(f"targeting on {ENV}: {JEV_KEY} serves jev")


if __name__ == "__main__":
    main()
