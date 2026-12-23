"""Bedrock handlers for the LaunchDarkly AI SDK, over the Converse API.

There is no LaunchDarkly Bedrock provider package, so this maps an evaluated
config (snippets already resolved by LaunchDarkly) onto one Converse call.
Agent-mode configs send their `instructions` as the system prompt; completion
configs send their system messages. Credentials come from the AWS profile in
the environment. Newer Claude models reject `temperature`, so leave it unset
in AgentControl.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Mapping
from typing import Any


def _converse_args(config: Mapping[str, Any], user_input: str | None,
                   variables: Mapping[str, Any] | None, history: list[dict[str, Any]] | None) -> dict[str, Any]:
    from launchdarkly_ai_server import parse_template

    msgs = list(config.get("messages") or [])
    system_texts = [m["content"] for m in msgs if m["role"] == "system"]
    if config.get("instructions"):
        system_texts.insert(0, config["instructions"])
    if variables:
        system_texts = [parse_template(t, dict(variables)) for t in system_texts]
    convo = [{"role": m["role"], "content": [{"text": m["content"]}]}
             for m in [*msgs, *(history or [])] if m["role"] in ("user", "assistant")]
    if user_input:
        convo.append({"role": "user", "content": [{"text": user_input}]})
    model = config.get("model") or {}
    params = model.get("parameters") or {}
    inference = {k: params[k] for k in ("temperature", "maxTokens", "topP") if k in params}
    return {"modelId": model["name"], "system": [{"text": t} for t in system_texts],
            "messages": convo, "inferenceConfig": inference}


def bedrock_handlers() -> list[Any]:
    """Handlers for ('Bedrock', 'messages') and ('Bedrock', 'agent')."""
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
        del tool_handlers  # no tools on these nodes; routing happens in code
        resp = await asyncio.to_thread(bedrock.converse, **_converse_args(config, user_input, variables, history))
        text = "".join(b.get("text", "") for b in resp["output"]["message"]["content"])
        u = resp.get("usage", {})
        return {"output": text,
                "usage": {"input_tokens": u.get("inputTokens", 0), "output_tokens": u.get("outputTokens", 0)}}

    return [create_handler(("Bedrock", "messages"), _call), create_handler(("Bedrock", "agent"), _call)]


def create_bedrock_handler() -> Any:
    """The completion-mode handler alone, as the type pilot uses it."""
    return bedrock_handlers()[0]
