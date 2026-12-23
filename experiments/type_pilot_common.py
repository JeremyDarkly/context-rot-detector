"""Shared pieces of the page-type pilot: config keys, snippet parsing, page input,
answer parsing. The Bedrock handler now lives in context_rot.llm."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from context_rot.llm import create_bedrock_handler  # noqa: F401  (re-exported for the pilot)
from context_rot.pipeline.page_types import (  # noqa: F401  (re-exported for the pilot)
    JEV_KEY, MAX_CHARS, SNIPPET_KEY, page_input, parse_jev, parse_snippet_types,
)

LLM_KEY = "page-type-llm"
LLM_MODELS = {
    "haiku": "us.anthropic.claude-haiku-5-5",
    # Sonnet 5.6 is blocked by an AWS Marketplace subscription error on this account; 5.5 stands in.
    "sonnet": "us.anthropic.claude-sonnet-5-5",
    "opus": "us.anthropic.claude-opus-5-6",
}
MODELS = ["jev", *LLM_MODELS]


def parse_llm(output: str, types: Mapping[str, str]) -> dict[str, Any]:
    m = re.search(r"\{.*\}", output, re.S)
    if not m:
        return {"primary": None, "secondary": [], "confidence": None, "parse_error": True}
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"primary": None, "secondary": [], "confidence": None, "parse_error": True}
    primary = d.get("primary") if d.get("primary") in types else None
    secondary = [s for s in d.get("secondary") or [] if s in types and s != primary]
    conf = d.get("confidence")
    return {"primary": primary, "secondary": secondary,
            "confidence": float(conf) if isinstance(conf, (int, float)) else None}
