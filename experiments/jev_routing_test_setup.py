"""Create the throwaway jev-routing-test config: completion mode, one Jev variation with classifiers."""

import json
import sys

sys.path.insert(0, "experiments")
from ld_api import PROJECT, check, client  # noqa: E402

KEY = "jev-routing-test"
from draft_types import TYPES  # noqa: E402

with client() as c:
    existing = c.get(f"/projects/{PROJECT}/ai-configs/{KEY}")
    if existing.status_code == 404:
        check(c.post(f"/projects/{PROJECT}/ai-configs", json={
            "key": KEY, "name": "Jev routing test (throwaway)", "mode": "completion",
            "description": "Checks whether a completion config can serve TypeSafe Jev with classifiers. Delete after.",
        }))
        print("created config")
    else:
        check(existing)
        print("config exists")

    body = {
        "key": "jev",
        "name": "Jev 1.16 classifier",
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
    }
    r = c.post(f"/projects/{PROJECT}/ai-configs/{KEY}/variations", json=body)
    print("create variation:", r.status_code)
    if r.status_code >= 400:
        print(r.text[:1500])
    else:
        v = r.json()
        print(json.dumps({k: v.get(k) for k in ("key", "modelConfigKey", "classifiers")}, indent=1)[:1500])
