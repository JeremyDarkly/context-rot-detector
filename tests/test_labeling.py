"""Labeling tool: taxonomy parsing, label validation and the HTTP API. Synthetic data only."""

import json
import re
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from context_rot.labeling.server import App, make_handler
from context_rot.labeling.store import LabelError, LabelStore, load_taxonomy

REPO = Path(__file__).resolve().parents[1]


def test_real_taxonomy_doc_parses():
    version, types = load_taxonomy(REPO / "docs" / "taxonomy.md")
    keys = [t.key for t in types]
    assert re.fullmatch(r"v\d+", version)
    assert len(keys) == 13 and len(set(keys)) == 13
    assert {t.lifecycle for t in types} == {"living", "snapshot", "time-bound", "other"}
    assert "tracking" in keys and "plan" not in keys


def store(tmp_path):
    return LabelStore(tmp_path / "labels.json", "v1", {"spec", "research", "meeting-notes"})


def test_put_validates_and_persists(tmp_path):
    s = store(tmp_path)
    out = s.put("1", {
        "primary": "spec", "secondary": ["research", "spec"],
        "rot": {"status": "stale", "macro": ["superseded"], "superseded_by": " PRD v2 ",
                "recommendation": "archive"},
        "note": "old",
    })
    assert out["secondary"] == ["research"]  # primary removed from secondary
    assert out["rot"]["superseded_by"] == "PRD v2"
    assert out["taxonomy_version"] == "v1"
    again = LabelStore(tmp_path / "labels.json", "v1", {"spec"})
    assert again.labels["1"]["primary"] == "spec"


@pytest.mark.parametrize("bad", [
    {"primary": "nope"},
    {"primary": "spec", "secondary": ["nope"]},
    {"primary": "spec", "rot": {"status": "rotten"}},
    {"primary": "spec", "rot": {"status": "stale", "micro": ["nope"]}},
    {"primary": "spec", "rot": {"status": "stale", "recommendation": "burn"}},
])
def test_rejects_bad_labels(tmp_path, bad):
    with pytest.raises(LabelError):
        store(tmp_path).put("1", bad)


def test_skip(tmp_path):
    assert store(tmp_path).put("1", {"skipped": True})["skipped"] is True


@pytest.fixture
def server(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "taxonomy.md").write_text((REPO / "docs" / "taxonomy.md").read_text())
    docs = [
        {"id": "10", "title": "B page", "url": "https://example/10", "container": "X",
         "container_name": "X", "last_modified": "2026-01-01T00:00:00.000Z", "version": 2},
        {"id": "11", "title": "A page", "url": "https://example/11", "container": "X",
         "container_name": "X", "last_modified": None, "version": 1},
    ]
    (tmp_path / "inventory.jsonl").write_text("\n".join(json.dumps(d) for d in docs))
    cache = tmp_path / "runs" / "cache" / "bodies"
    cache.mkdir(parents=True)
    (cache / "10.json").write_text(json.dumps({"id": "10", "version": 2, "body": "<h2>Goals</h2><p>Hi</p>"}))
    app = App(tmp_path)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", tmp_path
    httpd.shutdown()


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.loads(r.read())


def post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_api_round_trip(server):
    base, root = server
    assert [p["title"] for p in get(base + "/api/pages")] == ["A page", "B page"]
    page = get(base + "/api/page/10")
    assert page["headings"] == ["Goals"] and page["age_days"] is not None
    assert "not cached" in get(base + "/api/page/11")["excerpt"]

    status, _ = post(base + "/api/label/10", {"primary": "spec"})
    assert status == 200
    assert get(base + "/api/pages")[1]["labeled"] is True
    assert json.loads((root / "labels" / "labels.json").read_text())["labels"]["10"]["primary"] == "spec"

    status, err = post(base + "/api/label/10", {"primary": "bogus"})
    assert status == 400 and "unknown primary" in err["error"]
    status, _ = post(base + "/api/label/999", {"primary": "spec"})
    assert status == 404
