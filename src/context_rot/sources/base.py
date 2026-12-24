"""The interface every document source implements.

The graph only ever sees `Doc` and `Content`, so Drive, Jira or Glean can be
added later without touching anything downstream of the inventory.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class Doc:
    """Metadata for one document, as written to inventory.jsonl."""

    source: str
    id: str
    title: str
    url: str
    creator_id: str | None
    creator_name: str | None
    created: str | None  # ISO 8601
    last_modified: str | None  # ISO 8601
    last_modifier_name: str | None = None
    container: str | None = None  # Confluence space key, Drive folder, ...
    container_name: str | None = None
    version: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        """Globally unique id across sources."""
        return f"{self.source}:{self.id}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Content:
    """The body of one document at one version."""

    source: str
    id: str
    version: int | None
    format: str  # e.g. "confluence-storage", "markdown"
    body: str


class Source(Protocol):
    name: str

    def list_docs(self) -> Iterator[Doc]: ...

    def get_content(self, doc_id: str) -> Content: ...
