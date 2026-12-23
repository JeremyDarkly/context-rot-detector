"""Fallback: same Jev classifiers on a judge-mode config."""

import json
import sys

sys.path.insert(0, "experiments")
from draft_types import TYPES  # noqa: E402
from ld_api import PROJECT, check, client  # noqa: E402

KEY = "jev-judge-test"
with client() as c:
    r = c.get(f"/projects/{PROJECT}/ai-configs/{KEY}")
    if r.status_code == 404:
        r = c.post(f"/projects/{PROJECT}/ai-configs", json={
            "key": KEY, "name": "Jev judge test (throwaway)", "mode": "judge",
            "evaluationMetricKey": "$ld:ai:judge:jev-judge-test", "isInverted": False,
            "description": "Judge-mode fallback for the Jev classifier routing test. Delete after.",
        })
        print("create judge config:", r.status_code, r.text[:600] if r.status_code >= 400 else "")
    r = c.post(f"/projects/{PROJECT}/ai-configs/{KEY}/variations", json={
        "key": "jev", "name": "Jev 1.16 classifier",
        "modelConfigKey": "TypeSafe.jev-1.16.0",
        "model": {"modelName": "jev-1.16.0", "parameters": {}},
        "classifiers": [
            {"key": "page-type", "type": "enum",
             "instructions": "What kind of Confluence page is this? Pick the one primary type.",
             "criteria": TYPES},
            {"key": "is-meeting-record", "type": "bool",
             "instructions": "Is this page a record of a specific meeting?",
             "criteria": {"true": "Records a specific meeting.", "false": "Not a meeting record."}},
        ],
    })
    print("create variation:", r.status_code)
    print(r.text[:600] if r.status_code >= 400 else json.dumps(
        {k: r.json().get(k) for k in ("key", "modelConfigKey", "classifiers")}, indent=1)[:2000])
