import json

from context_rot.corpus import glean_cache


def test_missing_file_is_no_evidence(tmp_path):
    assert glean_cache.candidates({"id": "1", "last_modified": "2026-10-01T00:00:00Z"}, root=tmp_path) == []


def test_hits_become_candidates_marked_newer(tmp_path):
    hits = [{"source": "slack", "title": "Paused", "url": "u1", "date": "2026-11-02", "excerpt": "x" * 900},
            {"source": "jira", "title": "Old", "url": "u2", "date": "2026-09-01", "excerpt": "y"}]
    (tmp_path / "7.json").write_text(json.dumps({"page_id": "7", "hits": hits}))
    got = glean_cache.candidates({"id": "7", "last_modified": "2026-10-01T12:00:00Z"}, root=tmp_path)
    assert [c["id"] for c in got] == ["glean:0", "glean:1"]
    assert [c["newer"] for c in got] == [True, False]
    assert got[0]["source"] == "slack" and len(got[0]["excerpt"]) == glean_cache.EXCERPT_CHARS
