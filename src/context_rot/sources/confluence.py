"""Read-only Confluence source over the v1 REST API with a scoped token.

Scoped tokens only carry classic scopes, so this uses the v1 endpoints and the
api.atlassian.com gateway URL, not the site URL. Nothing here writes back.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from .base import Content, Doc

KEYRING_SERVICE = "confluence-rot-token"

# Pages created by me or these colleagues (see CLAUDE.md, Scope).
COLLEAGUE_ACCOUNT_IDS = (
    "712020:b317fa59-e7fe-41fb-bb1d-575fefb85047",  # Marek Poliks
    "712020:199beea5-f2d5-4a80-92b5-22ef57edce87",  # Eric Pietrowicz
    "712020:43f81961-31b0-49a7-9336-5422e39f825d",  # Paul Loeb
    "712020:c86d8492-c5ba-4d90-994e-12003ae330b8",  # Gautam Baghel
    "712020:bad80cde-0f00-42ca-a45c-695fd886791d",  # Kirsten Ealy
)

SEARCH_EXPAND = ",".join(
    [
        "content.history",
        "content.history.lastUpdated",
        "content.space",
        "content.version",
    ]
)


def scope_cql(account_ids: tuple[str, ...] = COLLEAGUE_ACCOUNT_IDS) -> str:
    ids = ", ".join(f'"{a}"' for a in account_ids)
    return f"type = page AND (creator = currentUser() OR creator in ({ids}))"


class ConfluenceError(RuntimeError):
    pass


def _cursor_from(next_link: str | None) -> str | None:
    if not next_link:
        return None
    values = parse_qs(urlsplit(next_link).query).get("cursor")
    return values[0] if values else None


class ConfluenceSource:
    name = "confluence"

    def __init__(
        self,
        cloud_id: str,
        email: str,
        token: str,
        *,
        cql: str | None = None,
        page_size: int = 50,
        client: httpx.Client | None = None,
        max_retries: int = 5,
    ) -> None:
        self.base_url = f"https://api.atlassian.com/ex/confluence/{cloud_id}"
        self.cql = cql or scope_cql()
        self.page_size = page_size
        self.max_retries = max_retries
        self._client = client or httpx.Client(timeout=30.0)
        # Credentials live on the request only; never in a URL, log or error.
        self._auth = httpx.BasicAuth(email, token)

    @classmethod
    def from_env(cls, **kwargs: Any) -> ConfluenceSource:
        """CLOUD_ID and EMAIL from the environment, token from the Keychain."""
        from .. import secrets

        cloud_id = os.environ.get("CLOUD_ID")
        email = os.environ.get("EMAIL")
        if not cloud_id or not email:
            raise ConfluenceError("CLOUD_ID and EMAIL must be set (see .env.example)")
        try:
            token = secrets.get(KEYRING_SERVICE)
        except secrets.MissingSecret as e:
            raise ConfluenceError(str(e)) from None
        return cls(cloud_id, email, token, **kwargs)

    # --- HTTP ---------------------------------------------------------------

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        for attempt in range(self.max_retries + 1):
            resp = self._client.get(
                url, params=params, auth=self._auth, headers={"Accept": "application/json"}
            )
            if resp.status_code in (429, 502, 503, 504) and attempt < self.max_retries:
                retry_after = resp.headers.get("Retry-After")
                delay = float(retry_after) if retry_after else min(2**attempt, 30)
                time.sleep(delay)
                continue
            break
        if resp.status_code in (401, 403):
            raise ConfluenceError(
                f"{resp.status_code} from Confluence: credentials rejected. "
                "Check the Keychain token (it expires) and EMAIL."
            )
        if resp.status_code >= 400:
            raise ConfluenceError(f"{resp.status_code} from GET {path}: {resp.text[:300]}")
        # A rejected token can fall back to anonymous and come back as a 200
        # with this message instead of a 401.
        if "not permitted to use Confluence" in resp.text[:2000]:
            raise ConfluenceError(
                "Confluence says 'not permitted to use Confluence': the request "
                "was treated as anonymous. Check the token and EMAIL."
            )
        return resp.json()

    # --- Source -------------------------------------------------------------

    def list_docs(self) -> Iterator[Doc]:
        # CQL search ignores `start` and pages by the cursor in _links.next.
        cursor: str | None = None
        seen_ids: set[str] = set()
        while True:
            params = {"cql": self.cql, "limit": self.page_size, "expand": SEARCH_EXPAND}
            if cursor:
                params["cursor"] = cursor
            data = self._get("/wiki/rest/api/search", params)
            results = data.get("results", [])
            links = data.get("_links") or {}

            page_ids = {str((r.get("content") or {}).get("id")) for r in results}
            if page_ids and page_ids <= seen_ids:
                raise ConfluenceError("Search returned a page already seen; paging is stuck.")
            seen_ids |= page_ids

            for result in results:
                doc = self._to_doc(result, site_base=links.get("base"))
                if doc is not None:
                    yield doc

            cursor = _cursor_from(links.get("next"))
            if not results or not cursor:
                return

    def get_content(self, doc_id: str) -> Content:
        data = self._get(
            f"/wiki/rest/api/content/{doc_id}", {"expand": "body.storage,version"}
        )
        return Content(
            source=self.name,
            id=str(data["id"]),
            version=(data.get("version") or {}).get("number"),
            format="confluence-storage",
            body=((data.get("body") or {}).get("storage") or {}).get("value", ""),
        )

    def search(self, cql: str, limit: int = 10) -> list[tuple[Doc, str]]:
        """One page of results for any CQL query, with Confluence's excerpt for each."""
        data = self._get(
            "/wiki/rest/api/search",
            {"cql": cql, "limit": limit, "expand": SEARCH_EXPAND, "excerpt": "highlight"},
        )
        base = (data.get("_links") or {}).get("base")
        out = []
        for result in data.get("results", []):
            doc = self._to_doc(result, site_base=base)
            if doc is not None:
                excerpt = re.sub(r"@@@(end)?hl@@@", "", result.get("excerpt") or "")
                out.append((doc, excerpt.strip()))
        return out

    # --- Mapping ------------------------------------------------------------

    def _to_doc(self, result: dict[str, Any], site_base: str | None) -> Doc | None:
        content = result.get("content")
        if not content or content.get("type") != "page":
            return None
        history = content.get("history") or {}
        created_by = history.get("createdBy") or {}
        last_updated = history.get("lastUpdated") or {}
        space = content.get("space") or {}
        version = content.get("version") or {}

        webui = (content.get("_links") or {}).get("webui") or result.get("url") or ""
        url = f"{site_base}{webui}" if site_base and webui.startswith("/") else webui

        return Doc(
            source=self.name,
            id=str(content["id"]),
            title=content.get("title") or result.get("title") or "",
            url=url,
            creator_id=created_by.get("accountId"),
            creator_name=created_by.get("displayName") or created_by.get("publicName"),
            created=history.get("createdDate"),
            last_modified=last_updated.get("when")
            or version.get("when")
            or result.get("lastModified"),
            last_modifier_name=(last_updated.get("by") or {}).get("displayName"),
            container=space.get("key"),
            container_name=space.get("name"),
            version=last_updated.get("number") or version.get("number"),
            extra={"status": content.get("status")},
        )
