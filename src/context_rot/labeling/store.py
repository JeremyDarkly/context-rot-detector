"""Gold labels for page type and rot, kept in labels/labels.json (gitignored).

Types come from docs/taxonomy.md so the labeler can't drift from the doc.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Rot vocabulary (labels, not prompts).
ROT_STATUS = {
    "current": "Still useful and valid as it stands",
    "partly-stale": "Still useful, but some of it is out of date",
    "stale": "No longer useful as it stands",
    "unsure": "Can't tell without more context",
}
MICRO_REASONS = {
    "wrong-facts": "Wrong facts, numbers or versions",
    "renamed": "Renamed features or products",
    "broken-links": "Broken or dead links",
    "departed-owner": "Owner or named people have moved on",
    "stale-tickets": "Closed tickets or finished work described as open",
}
MACRO_REASONS = {
    "superseded": "A newer page replaces it",
    "project-ended": "The project shipped, stopped or ended",
    "period-ended": "The period it covers is over",
    "audience-gone": "Nobody it was written for still needs it",
}
RECOMMENDATIONS = {
    "leave": "Leave alone",
    "update": "Update",
    "archive": "Archive",
    "merge": "Merge into another page",
}


@dataclass(frozen=True)
class PageType:
    key: str
    lifecycle: str
    what: str
    signs: str


def load_taxonomy(path: Path) -> tuple[str, list[PageType]]:
    """Read the version and the type tables from docs/taxonomy.md."""
    text = path.read_text(encoding="utf-8")
    m = re.search(r"\*\*Version:\*\*\s*(v\d+)", text)
    version = m.group(1) if m else "unknown"
    types: list[PageType] = []
    lifecycle = None
    for line in text.splitlines():
        h = re.match(r"^###\s+(\w[\w-]*)", line)
        if h:
            lifecycle = h.group(1).lower()
            continue
        if line.startswith("## "):
            lifecycle = None
        row = re.match(r"^\|\s*`([a-z-]+)`\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*$", line)
        if row and lifecycle:
            types.append(PageType(row.group(1), lifecycle, row.group(2), row.group(3)))
    if not types:
        raise ValueError(f"No page types found in {path}")
    return version, types


class LabelError(ValueError):
    pass


class LabelStore:
    def __init__(self, path: Path, taxonomy_version: str, type_keys: set[str]) -> None:
        self.path = path
        self.taxonomy_version = taxonomy_version
        self.type_keys = type_keys
        self.labels: dict[str, dict[str, Any]] = {}
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.labels = data.get("labels", {})

    def validate(self, label: dict[str, Any]) -> dict[str, Any]:
        if label.get("skipped"):
            return {"skipped": True, "note": str(label.get("note", ""))[:2000]}
        primary = label.get("primary")
        if primary not in self.type_keys:
            raise LabelError(f"unknown primary type {primary!r}")
        secondary = [t for t in label.get("secondary", []) if t != primary]
        if unknown := set(secondary) - self.type_keys:
            raise LabelError(f"unknown secondary types {sorted(unknown)}")
        out: dict[str, Any] = {"primary": primary, "secondary": sorted(set(secondary))}

        rot = label.get("rot")
        if rot:
            status = rot.get("status")
            if status not in ROT_STATUS:
                raise LabelError(f"unknown rot status {status!r}")
            micro = rot.get("micro", [])
            macro = rot.get("macro", [])
            if bad := (set(micro) - MICRO_REASONS.keys()) | (set(macro) - MACRO_REASONS.keys()):
                raise LabelError(f"unknown rot reasons {sorted(bad)}")
            rec = rot.get("recommendation")
            if rec is not None and rec not in RECOMMENDATIONS:
                raise LabelError(f"unknown recommendation {rec!r}")
            out["rot"] = {
                "status": status,
                "micro": sorted(set(micro)),
                "macro": sorted(set(macro)),
                "superseded_by": str(rot.get("superseded_by", "")).strip()[:500],
                "recommendation": rec,
            }
        out["note"] = str(label.get("note", "")).strip()[:2000]
        return out

    def put(self, page_id: str, label: dict[str, Any]) -> dict[str, Any]:
        clean = self.validate(label)
        clean["taxonomy_version"] = self.taxonomy_version
        clean["labeled_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        self.labels[page_id] = clean
        self._save()
        return clean

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"labels": self.labels}, indent=1, sort_keys=True), encoding="utf-8"
        )
        os.replace(tmp, self.path)
