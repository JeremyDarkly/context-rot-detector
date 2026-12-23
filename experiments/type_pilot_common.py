"""Shared pieces of the page-type pilot: config keys, snippet parsing, page input,
answer parsing and a Bedrock handler for the LaunchDarkly AI SDK."""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Callable, Mapping
from typing import Any

from context_rot.storage import parse

SNIPPET_KEY = "page-taxonomy"
JEV_KEY = "page-type-jev"
LLM_KEY = "page-type-llm"
LLM_MODELS = {
    "haiku": "us.anthropic.claude-haiku-5-5",
    # Sonnet 5.6 is blocked by an AWS Marketplace subscription error on this account; 5.5 stands in.
    "sonnet": "us.anthropic.claude-sonnet-5-5",
    "opus": "us.anthropic.claude-opus-5-6",
}
MODELS = ["jev", *LLM_MODELS]
MAX_CHARS = 8000  # same page text for every model

_TYPE_LINE = re.compile(r"^- ([a-z][a-z-]*): (.+)$")


def parse_snippet_types(text: str) -> dict[str, str]:
    """`- key: description` lines from the taxonomy snippet, in order."""
    types = {}
    for line in text.splitlines():
        m = _TYPE_LINE.match(line.strip())
        if m:
            types[m.group(1)] = m.group(2)
    if len(set(types.values())) != len(types):
        raise ValueError("type descriptions must be unique: Jev reports the description, not the key")
    return types


def page_input(doc: Mapping[str, Any], body: str) -> str:
    p = parse(body)
    return (
        f"Title: {doc['title']}\nSpace: {doc['container_name']}\n"
        f"Headings: {' | '.join(p['headings'][:30])}\n"
        f"Macros: {', '.join(sorted(set(p['macros'])))}\n\n{p['text'][:MAX_CHARS]}"
    )


def parse_jev(output: str, types: Mapping[str, str]) -> dict[str, Any]:
    by_desc = {v: k for k, v in types.items()}
    result = next(r for r in json.loads(output)["results"] if r["key"] == "page-type")
    primary = by_desc.get(result["reason"], result["reason"] if result["reason"] in types else None)
    return {"primary": primary, "secondary": [], "confidence": result["score"]}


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


def create_bedrock_handler():
    """A minimal `('Bedrock', 'messages')` handler over the Converse API.

    The SDK hands it the evaluated variation (snippet already resolved by LaunchDarkly).
    Credentials come from the AWS profile in the environment.
    """
    import boto3
    from launchdarkly_ai_server import create_handler

    session = boto3.Session(profile_name=os.environ.get("AWS_PROFILE") or None,
                            region_name=os.environ.get("AWS_REGION", "us-east-1"))
    bedrock = session.client("bedrock-runtime")

    async def _call(
        config: Mapping[str, Any],
        user_input: str | None = None,
        tool_handlers: Mapping[str, Callable[..., Any]] | None = None,
        variables: dict[str, Any] | None = None,
        history: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        del tool_handlers, variables
        msgs = list(config.get("messages") or [])
        system = [{"text": m["content"]} for m in msgs if m["role"] == "system"]
        convo = [{"role": m["role"], "content": [{"text": m["content"]}]}
                 for m in [*msgs, *(history or [])] if m["role"] in ("user", "assistant")]
        if user_input:
            convo.append({"role": "user", "content": [{"text": user_input}]})
        model = config.get("model") or {}
        params = model.get("parameters") or {}
        inference = {k2: params[k1] for k1, k2 in
                     (("temperature", "temperature"), ("maxTokens", "maxTokens"), ("topP", "topP"))
                     if k1 in params}
        resp = await asyncio.to_thread(
            bedrock.converse, modelId=model["name"], system=system, messages=convo,
            inferenceConfig=inference,
        )
        text = "".join(b.get("text", "") for b in resp["output"]["message"]["content"])
        u = resp.get("usage", {})
        return {"output": text,
                "usage": {"input_tokens": u.get("inputTokens", 0), "output_tokens": u.get("outputTokens", 0)}}

    return create_handler(("Bedrock", "messages"), _call)
