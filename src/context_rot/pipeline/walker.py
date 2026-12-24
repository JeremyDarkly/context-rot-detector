"""Walk a LaunchDarkly agent graph in code.

The SDK's own `graph().invoke` lets the model pick one handoff and follows a
single path. Here the graph still comes from AgentControl (`resolve_graph`),
but routing and parallelism are ours:

- An edge whose handoff JSON has `"routes": [...]` is taken only when the
  source node's output has a `"route"` in that list. Other edges are always
  taken. A route no edge accepts is an error (fail closed).
- Every node starts as soon as all of its parents have finished, so siblings
  run in parallel, and a node with several parents waits for every parent
  that was actually reached (fan-in). A node no taken edge reaches never runs.
- `run_node` still does the per-node work: tracking and the node's judges.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

BuildInput = Callable[[str, "WalkState"], Awaitable[str]]


class RouteError(RuntimeError):
    pass


@dataclass
class NodeResult:
    key: str
    output: str
    parsed: Any
    usage: dict[str, int]
    latency_s: float
    model: str = ""
    judge_results: Any = None


@dataclass
class WalkState:
    """What node inputs are built from: the caller's data and finished nodes' results."""

    data: dict[str, Any]
    results: dict[str, NodeResult] = field(default_factory=dict)

    def parsed(self, key: str) -> Any:
        r = self.results.get(key)
        return r.parsed if r else None


def parse_json(text: str) -> Any:
    """The first JSON object in a model reply, tolerating fences and prose; None if there isn't one."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def edge_taken(handoff: Mapping[str, Any] | None, source_output: Any) -> bool:
    routes = (handoff or {}).get("routes")
    if routes is None:
        return True
    route = source_output.get("route") if isinstance(source_output, dict) else None
    return route in routes


def check_route(node_key: str, edges: list[Any], source_output: Any) -> None:
    routed = [e for e in edges if (e.handoff or {}).get("routes") is not None]
    if routed and not any(edge_taken(e.handoff, source_output) for e in routed):
        route = source_output.get("route") if isinstance(source_output, dict) else None
        accepted = sorted({r for e in routed for r in e.handoff["routes"]})
        raise RouteError(f"{node_key} returned route {route!r}; edges accept {accepted}")


async def walk(graph: Any, build_input: BuildInput, data: dict[str, Any]) -> WalkState:
    """Run every reachable node once. Raises if a node fails or a route is unknown."""
    if not getattr(graph, "enabled", False) or graph.root is None:
        raise RuntimeError(f"graph {getattr(graph, 'key', '?')} is disabled or has no root")
    state = WalkState(data=data)
    parents: dict[str, list[Any]] = {}
    keys = {graph.root.key}
    frontier = [graph.root.key]
    while frontier:  # collect every node and its incoming edges
        nxt = []
        for k in frontier:
            for e in graph.edges_from(k):
                parents.setdefault(e.target_key, []).append(e)
                if e.target_key not in keys:
                    keys.add(e.target_key)
                    nxt.append(e.target_key)
        frontier = nxt

    done: dict[str, asyncio.Future] = {k: asyncio.get_running_loop().create_future() for k in keys}

    async def run(key: str) -> None:
        try:
            incoming = parents.get(key, [])
            reached_from = []
            for e in incoming:
                src = await done[e.source_key]  # None if the parent never ran
                if src is not None and edge_taken(e.handoff, src.parsed):
                    reached_from.append(e.source_key)
            if incoming and not reached_from:
                done[key].set_result(None)
                return
            node = graph.get_node(key)
            text = await build_input(key, state)
            t = time.monotonic()
            opts = {"from": graph.get_node(reached_from[0])} if reached_from else {}
            res = await graph.run_node(node, text, opts)
            if parse_json(res["response"]) is None:  # a cut-off or malformed reply: one retry
                res = await graph.run_node(node, text, opts)
            out = res["response"]
            usage = res.get("usage") or {}  # run_node returns a dict; config().invoke a UsageDict
            if not isinstance(usage, dict):
                usage = {"input": getattr(usage, "input", 0), "output": getattr(usage, "output", 0)}
            result = NodeResult(
                key=key, output=out, parsed=parse_json(out),
                usage={"input": usage.get("input", 0), "output": usage.get("output", 0)},
                latency_s=round(time.monotonic() - t, 2), judge_results=res.get("judge_results"),
                model=((node.config or {}).get("model") or {}).get("name", ""),
            )
            if result.parsed is None:
                raise RuntimeError(f"{key} did not return JSON: {out[:200]!r}")
            check_route(key, graph.edges_from(key), result.parsed)
            state.results[key] = result
            done[key].set_result(result)
        except BaseException as e:
            if not done[key].done():
                done[key].set_exception(e)
            raise

    tasks = [asyncio.create_task(run(k)) for k in keys]
    try:
        await asyncio.gather(*tasks)
    finally:
        for t in tasks:
            t.cancel()
        for f in done.values():  # don't leave "exception never retrieved" warnings behind
            if f.done() and not f.cancelled():
                f.exception()
    return state
