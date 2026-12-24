import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from context_rot.corpus.confluence_related import query_terms, related_cql
from context_rot.corpus.public_docs import tokens
from context_rot.llm import _converse_args
from context_rot.pipeline.nodes import EDGES, NODES, ROOT, RUBRIC_REF
from context_rot.pipeline.report import rescore_queue, score, stale_ish
from context_rot.pipeline.setup import rubric_text
from context_rot.pipeline.walker import RouteError, edge_taken, parse_json, walk

# --- walker ------------------------------------------------------------------


@dataclass
class Edge:
    source_key: str
    target_key: str
    handoff: dict | None


@dataclass
class Node:
    key: str
    config: dict


class FakeGraph:
    """The parts of the SDK's GraphDefinition the walker uses."""

    enabled = True
    key = "fake"

    def __init__(self, outputs: dict[str, dict], edges=EDGES, root=ROOT, delay: dict[str, float] | None = None):
        self.outputs = outputs
        self.edges = [Edge(s, t, h) for s, t, h in edges]
        self.root = Node(root, {})
        self.delay = delay or {}
        self.calls: list[str] = []
        self.inputs: dict[str, str] = {}
        self.froms: dict[str, str | None] = {}
        self.running: set[str] = set()
        self.overlaps: set[frozenset] = set()

    def edges_from(self, key):
        return [e for e in self.edges if e.source_key == key]

    def get_node(self, key):
        return Node(key, {"model": {"name": "m"}})

    async def run_node(self, node, text, opts):
        self.calls.append(node.key)
        self.inputs[node.key] = text
        self.froms[node.key] = opts.get("from").key if opts.get("from") else None
        for other in self.running:
            self.overlaps.add(frozenset({node.key, other}))
        self.running.add(node.key)
        await asyncio.sleep(self.delay.get(node.key, 0))
        self.running.discard(node.key)
        out = self.outputs[node.key]
        return {"response": out if isinstance(out, str) else json.dumps(out), "usage": {"input": 3, "output": 2}}


async def echo_input(key, state):
    return f"{key} after {sorted(state.results)}"


def outputs(route: str) -> dict:
    return {
        "rot-triage": {"route": route}, "rot-claims": {"claims": []}, "rot-verify": {"checks": []},
        "rot-purpose": {"macro": []}, "rot-score": {"status": "current"}, "rot-recommend": {"recommendation": "leave"},
    }


def test_deep_route_runs_both_branches_in_parallel_and_fans_in():
    g = FakeGraph(outputs("deep"), delay={"rot-claims": 0.05, "rot-purpose": 0.05})
    state = asyncio.run(walk(g, echo_input, {}))
    assert set(g.calls) == set(NODES)
    assert frozenset({"rot-claims", "rot-purpose"}) in g.overlaps
    # scoring waits for both branches
    assert "rot-verify" in g.inputs["rot-score"] and "rot-purpose" in g.inputs["rot-score"]
    assert g.calls[-1] == "rot-recommend"
    assert state.results["rot-score"].usage == {"input": 3, "output": 2}
    assert state.results["rot-score"].model == "m"


def test_light_route_skips_claims():
    g = FakeGraph(outputs("light"))
    asyncio.run(walk(g, echo_input, {}))
    assert "rot-claims" not in g.calls and "rot-verify" not in g.calls
    assert g.calls[-2:] == ["rot-score", "rot-recommend"]
    assert g.froms["rot-score"] == "rot-purpose"


def test_skip_route_goes_straight_to_scoring():
    g = FakeGraph(outputs("skip"))
    asyncio.run(walk(g, echo_input, {}))
    assert g.calls == ["rot-triage", "rot-score", "rot-recommend"]


def test_unknown_route_fails_closed():
    g = FakeGraph(outputs("sideways"))
    with pytest.raises(RouteError, match="sideways"):
        asyncio.run(walk(g, echo_input, {}))
    assert g.calls == ["rot-triage"]


def test_non_json_reply_is_an_error():
    o = outputs("light")
    o["rot-purpose"] = "I think it's fine."
    with pytest.raises(RuntimeError, match="did not return JSON"):
        asyncio.run(walk(FakeGraph(o), echo_input, {}))


def test_edge_taken_and_parse_json():
    assert edge_taken(None, {})
    assert edge_taken({}, {"route": "x"})
    assert edge_taken({"routes": ["a"]}, {"route": "a"})
    assert not edge_taken({"routes": ["a"]}, {"route": "b"})
    assert not edge_taken({"routes": ["a"]}, None)
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json("no json") is None


def test_every_triage_route_reaches_scoring():
    routed = {r for s, _, h in EDGES if s == ROOT for r in h.get("routes", [])}
    assert routed == {"skip", "light", "deep"}
    for route in routed:
        g = FakeGraph(outputs(route))
        asyncio.run(walk(g, echo_input, {}))
        assert "rot-score" in g.calls


def test_only_scoring_reads_the_rubric():
    assert [k for k, n in NODES.items() if RUBRIC_REF in n["instructions"]] == ["rot-score"]


# --- corpus ------------------------------------------------------------------

FULL = """# LaunchDarkly

> intro

# Guarded rollouts
Source: https://launchdarkly.com/docs/home/releases/guarded-rollouts

Guarded rollouts release a flag gradually and watch metrics.

If a metric regresses, LaunchDarkly can roll back automatically.

# Relay Proxy
Source: https://launchdarkly.com/docs/sdk/relay-proxy

The Relay Proxy keeps a local copy of flag data.
"""


def test_parse_full_splits_pages_and_passages():
    from context_rot.corpus.public_docs import parse_full
    ps = parse_full(FULL, passage_chars=70)
    assert [p.title for p in ps] == ["Guarded rollouts", "Guarded rollouts", "Relay Proxy"]
    assert ps[1].text.startswith("If a metric regresses")
    assert ps[2].url == "https://launchdarkly.com/docs/sdk/relay-proxy"


def test_search_ranks_by_body_text():
    from context_rot.corpus.public_docs import PublicDocs
    docs = PublicDocs(text=FULL)
    top = docs.search("automatic rollback when a metric regresses", k=2)
    assert top[0][1].title == "Guarded rollouts"
    assert docs.search("relay proxy local copy")[0][1].title == "Relay Proxy"
    assert docs.search("zzz") == []
    assert tokens("How do I use the Relay Proxy v8.2?") == ["relay", "proxy", "v8.2"]


def test_related_query():
    assert query_terms("Overview: Guarded Rollouts plan (2025)", ["Rollback metrics"]) == [
        "guarded", "rollouts", "rollback", "metrics"]
    terms = query_terms("Meeting notes 2025-01-02 Guarded Rollouts")
    assert "meeting" not in terms and "guarded" in terms
    cql = related_cql(['say "hi"', "there"], "123")
    assert cql == 'type = page AND id != 123 AND siteSearch ~ "say hi there"'
    with pytest.raises(ValueError):
        related_cql(["x"], "123 OR 1=1")


# --- setup, handler ------------------------------------------------------------


def test_rubric_doc_parses():
    version, text = rubric_text(Path("docs/rubric.md"))
    assert version.startswith("v")
    for key in ["current", "partly-stale", "stale", "unsure", "superseded", "period-ended", "wrong-facts"]:
        assert key in text


def test_converse_args_agent_mode():
    cfg = {"instructions": "Be {{tone}}.", "model": {"name": "m1", "parameters": {"maxTokens": 9, "other": 1}}}
    args = _converse_args(cfg, "page text", {"tone": "brief"}, None)
    assert args["system"] == [{"text": "Be brief."}]
    assert args["messages"] == [{"role": "user", "content": [{"text": "page text"}]}]
    assert args["inferenceConfig"] == {"maxTokens": 9}
    assert args["modelId"] == "m1"


# --- report ------------------------------------------------------------------


def rec(pid, status, micro=(), macro=(), recommendation="leave"):
    return {"page_id": pid, "verdict": {"status": status, "micro": list(micro), "macro": list(macro),
                                        "recommendation": recommendation}}


def gold(status, micro=(), macro=(), recommendation=None):
    return {"rot": {"status": status, "micro": list(micro), "macro": list(macro), "recommendation": recommendation}}


def test_score_and_rescore_queue():
    records = [rec("a", "current"), rec("b", "stale", macro=["superseded"], recommendation="merge"),
               rec("c", "partly-stale"), rec("d", "current"), {"page_id": "e", "error": "boom"}]
    labels = {"a": gold("current"), "b": gold("current", recommendation="leave"),
              "c": gold("stale", macro=["superseded"]), "d": gold("unsure"), "e": gold("current")}
    s = score(records, labels)
    assert s["n"] == 4 and s["exact"] == 1
    assert s["binary_n"] == 3 and s["binary_agree"] == 2  # d is unsure, left out
    assert s["precision"] == 0.5 and s["recall"] == 1.0
    assert s["reasons"]["superseded"] == {"predicted": 1, "labeled": 1, "both": 0}
    assert s["rec_n"] == 1 and s["rec_agree"] == 0
    assert rescore_queue(s["pairs"]) == ["b", "c", "d", "a"]
    assert stale_ish("unsure") is None and stale_ish("partly-stale") is True
