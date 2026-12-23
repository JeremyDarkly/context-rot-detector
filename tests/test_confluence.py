"""Confluence source against a fake transport. Fixtures are synthetic: no
fetched content and no real tokens belong in this repo."""

import json

import httpx
import pytest

from context_rot.inventory import dedupe, run
from context_rot.sources.confluence import ConfluenceError, ConfluenceSource, scope_cql

FAKE_TOKEN = "fake-token-for-tests"


def result(i: int, version: int = 1, type_: str = "page") -> dict:
    return {
        "content": {
            "id": str(i),
            "type": type_,
            "status": "current",
            "title": f"Page {i}",
            "space": {"key": "SE", "name": "Sales Engineering"},
            "version": {"number": version, "when": "2025-01-02T00:00:00.000Z"},
            "history": {
                "createdBy": {"accountId": "acct-1", "displayName": "Someone"},
                "createdDate": "2024-01-01T00:00:00.000Z",
                "lastUpdated": {
                    "number": version,
                    "when": "2025-06-01T00:00:00.000Z",
                    "by": {"displayName": "Editor"},
                },
            },
            "_links": {"webui": f"/spaces/SE/pages/{i}"},
        },
        "lastModified": "2025-06-01T00:00:00.000Z",
    }


def make_source(handler, page_size=2) -> tuple[ConfluenceSource, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(wrapped))
    src = ConfluenceSource(
        "cloud-123", "me@example.com", FAKE_TOKEN, page_size=page_size, client=client
    )
    return src, seen


def search_pages(total: int):
    """Mimics CQL search: ignores `start`, pages by an opaque cursor."""
    items = [result(i) for i in range(total)]

    def handler(request: httpx.Request) -> httpx.Response:
        assert "start" not in request.url.params
        start = int(request.url.params.get("cursor", "0"))
        limit = int(request.url.params["limit"])
        links = {"base": "https://example.atlassian.net/wiki"}
        if start + limit < total:
            links["next"] = f"/rest/api/search?cql=x&limit={limit}&cursor={start + limit}"
        return httpx.Response(
            200, json={"results": items[start : start + limit], "totalSize": total, "_links": links}
        )

    return handler


def test_pages_by_cursor():
    src, seen = make_source(search_pages(5), page_size=2)
    docs = list(src.list_docs())
    assert [d.id for d in docs] == ["0", "1", "2", "3", "4"]
    assert [r.url.params.get("cursor") for r in seen] == [None, "2", "4"]


def test_exact_multiple_stops_without_extra_request():
    src, seen = make_source(search_pages(4), page_size=2)
    assert len(list(src.list_docs())) == 4
    assert len(seen) == 2


def test_repeated_page_fails_fast():
    # The real failure: the API returned the same full page for every request.
    def handler(request):
        return httpx.Response(
            200,
            json={
                "results": [result(0), result(1)],
                "_links": {"next": "/rest/api/search?cursor=abc"},
            },
        )

    src, seen = make_source(handler, page_size=2)
    with pytest.raises(ConfluenceError, match="stuck"):
        list(src.list_docs())
    assert len(seen) == 2


def test_request_shape_and_auth_not_in_url():
    src, seen = make_source(search_pages(1))
    list(src.list_docs())
    req = seen[0]
    assert req.url.host == "api.atlassian.com"
    assert req.url.path == "/ex/confluence/cloud-123/wiki/rest/api/search"
    assert req.url.params["cql"] == scope_cql()
    assert "content.history" in req.url.params["expand"]
    assert req.headers["Authorization"].startswith("Basic ")
    assert FAKE_TOKEN not in str(req.url)


def test_maps_fields():
    src, _ = make_source(search_pages(1))
    (doc,) = list(src.list_docs())
    assert doc.key == "confluence:0"
    assert doc.url == "https://example.atlassian.net/wiki/spaces/SE/pages/0"
    assert doc.creator_id == "acct-1"
    assert doc.created == "2024-01-01T00:00:00.000Z"
    assert doc.last_modified == "2025-06-01T00:00:00.000Z"
    assert doc.container == "SE"
    assert doc.version == 1


def test_skips_non_pages():
    def handler(request):
        return httpx.Response(200, json={"results": [result(1, type_="blogpost")]})

    src, _ = make_source(handler)
    assert list(src.list_docs()) == []


def test_anonymous_fallback_is_an_error():
    def handler(request):
        return httpx.Response(
            200, json={"message": "Current user not permitted to use Confluence"}
        )

    src, _ = make_source(handler)
    with pytest.raises(ConfluenceError, match="anonymous"):
        list(src.list_docs())


def test_401_error_does_not_leak_token():
    src, _ = make_source(lambda r: httpx.Response(401, text="Unauthorized"))
    with pytest.raises(ConfluenceError) as exc:
        list(src.list_docs())
    assert FAKE_TOKEN not in str(exc.value)


def test_retries_on_429(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    calls = iter([httpx.Response(429, headers={"Retry-After": "0"})])

    def handler(request):
        return next(calls, None) or search_pages(1)(request)

    src, seen = make_source(handler)
    assert len(list(src.list_docs())) == 1
    assert len(seen) == 2


def test_get_content():
    def handler(request):
        assert request.url.path.endswith("/wiki/rest/api/content/42")
        assert request.url.params["expand"] == "body.storage,version"
        return httpx.Response(
            200,
            json={
                "id": "42",
                "version": {"number": 7},
                "body": {"storage": {"value": "<p>hi</p>"}},
            },
        )

    src, _ = make_source(handler)
    c = src.get_content("42")
    assert (c.id, c.version, c.format, c.body) == ("42", 7, "confluence-storage", "<p>hi</p>")


def test_dedupe_keeps_highest_version():
    src, _ = make_source(search_pages(0))
    a = src._to_doc(result(1, version=2), None)
    b = src._to_doc(result(1, version=3), None)
    c = src._to_doc(result(2), None)
    out = dedupe([a, c, b])
    assert [(d.id, d.version) for d in out] == [("1", 3), ("2", 1)]


def test_run_writes_jsonl(tmp_path):
    src, _ = make_source(search_pages(3))
    out = tmp_path / "inventory.jsonl"
    run([src], out)
    lines = [json.loads(l) for l in out.read_text().splitlines()]
    assert [l["id"] for l in lines] == ["0", "1", "2"]
    assert all("snapshot_at" in l for l in lines)
    assert not (tmp_path / "inventory.jsonl.tmp").exists()
