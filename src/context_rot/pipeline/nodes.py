"""What `rot-setup` pushes to AgentControl: the graph's nodes and edges.

These are the starting values only. Once the configs exist, AgentControl is
the source of truth: change prompts and models there, and measure every change
against the labels before it counts. `rot-setup` creates what is missing and
leaves existing variations alone unless run with --overwrite.
"""

from __future__ import annotations

GRAPH_KEY = "rot-graph"
RUBRIC_SNIPPET = "rot-rubric"

HAIKU = "us.anthropic.claude-haiku-5-5"
SONNET = "us.anthropic.claude-sonnet-5-5"  # Sonnet 5.6 is blocked by a Marketplace error on this account

JSON_ONLY = "Reply with JSON only, no prose and no code fence."
RUBRIC_REF = "@@RUBRIC@@"  # rot-setup swaps in {{snippet.rot-rubric#<version>}}

NODES: dict[str, dict] = {
    "rot-triage": {
        "name": "Rot: triage",
        "model": HAIKU,
        "max_tokens": 2000,
        "instructions": f"""You decide how much checking a Confluence page needs before it is judged for staleness.

You get the page's type and lifecycle, its dates, and the start of its text. Choose one route:
- "skip": nothing to check. The page is a stub, a blank or unfilled template, nearly empty, or personal admin.
- "light": check its purpose only (has the project or period ended, has a newer page replaced it). Use this for snapshot pages (meeting notes, research, decision records, opinion) and for specs, launches and tracking pages that make few claims about how the product works.
- "deep": check its claims as well as its purpose. Use this for living pages (reference, enablement, hubs) and for any page that states how LaunchDarkly features, APIs, SDKs or versions work, since those can become wrong.

{JSON_ONLY}
{{"route": "skip" | "light" | "deep", "reason": "<one sentence>"}}""",
    },
    "rot-claims": {
        "name": "Rot: claim extraction",
        "model": SONNET,
        "max_tokens": 3000,
        "instructions": f"""You pull checkable factual claims out of a Confluence page, so each can be checked against the current LaunchDarkly docs.

Pick at most 8 claims, the ones most likely to have gone out of date:
- how a LaunchDarkly feature, API, SDK, integration or setting works, or what it is called
- versions, limits, prices, plan names and dates of releases
- named owners or contacts, and the state of tickets or projects

Leave out opinions, plans, customer facts and anything only the author could know. Quote or closely paraphrase the page. For each claim write a short keyword query for searching the docs (feature and product names, no filler).

{JSON_ONLY}
{{"claims": [{{"claim": "<the claim>", "kind": "product" | "version" | "link" | "person" | "ticket" | "other", "query": "<keywords>"}}]}}""",
    },
    "rot-verify": {
        "name": "Rot: claim verification",
        "model": SONNET,
        "max_tokens": 4000,
        "instructions": f"""You check claims from a Confluence page against passages from the current public LaunchDarkly docs.

For each claim give a verdict:
- "supported": the evidence agrees with it.
- "contradicted": the evidence clearly says otherwise, for example a feature renamed, a behaviour changed or a version replaced. Quote the evidence.
- "unverifiable": the evidence doesn't settle it. This includes every claim about people, tickets or links, which the docs can't check. When in doubt, use this.

For a contradicted claim, give the reason: "wrong-facts" or "renamed". Never mark a claim contradicted from your own memory of the product; only from the evidence given.

{JSON_ONLY}
{{"checks": [{{"claim": "<claim>", "verdict": "supported" | "contradicted" | "unverifiable", "reason": "wrong-facts" | "renamed" | null, "evidence": "<short quote and url, or empty>"}}]}}""",
    },
    "rot-purpose": {
        "name": "Rot: purpose and superseded check",
        "model": SONNET,
        "max_tokens": 3000,
        "instructions": f"""You judge whether a Confluence page still serves its purpose, and whether a newer page has replaced it.

You get the page (type, lifecycle, dates, text), today's date, the page's family (its parent, its most recently changed sibling pages and its child pages, each with dates and the start of its text), and candidate pages from a site-wide search, each marked newer or not.

The family is the best evidence that the situation has moved on. A banner on the parent or on siblings ("this project has been paused", "deprecated", "no longer the source of truth"), or newer siblings that carry the same work forward, mean the effort paused, ended or changed. If this page carries the same banner, or is plainly a dated record, that is fine. If it describes the effort as live and says nothing, that is "project-ended".

Some candidates may come from other company sources (Slack, Jira, Gong, Drive and others), each marked with its source. Count one as a sign that the situation moved on only if it says so directly: the effort was paused, stopped, shipped, cancelled or decided differently, or it is a newer document with the same purpose for the same reader. Newer activity on a related topic (meetings, tickets, threads, other projects, the product being used) is not by itself a sign that this page's effort ended or that the page was replaced. Only a document, such as a published guide or a newer page, can be "superseded_by"; a message or ticket cannot.

Decide which of these apply:
- "superseded": a candidate covers the same purpose for the same reader, is newer, and would replace this page. A merely related page is not a replacement. Give its id.
- "project-ended": the project or effort it serves has shipped, paused, stopped or ended, judging by the page itself, its family, the dates or the candidates, and the page doesn't say so.
- "period-ended": the period it covers (a quarter, an event, a sprint) is over.
- "audience-gone": nobody it was written for still needs it.

An old page is not stale for being old. Return an empty list when none apply.

{JSON_ONLY}
{{"macro": ["superseded" | "project-ended" | "period-ended" | "audience-gone"], "superseded_by": "<candidate id or empty>", "reason": "<one or two sentences>"}}""",
    },
    "rot-score": {
        "name": "Rot: scoring",
        "model": SONNET,
        "max_tokens": 3000,
        "instructions": f"""You give the final staleness verdict for a Confluence page, under this rubric:

@@RUBRIC@@

You get the page's type, lifecycle and dates, the triage route, the claim checks (if any) and the purpose check (if any). Use only the reasons the evidence supports.

{JSON_ONLY}
{{"status": "current" | "partly-stale" | "stale" | "unsure", "micro": ["wrong-facts" | "renamed" | "broken-links" | "departed-owner" | "stale-tickets"], "macro": ["superseded" | "project-ended" | "period-ended" | "audience-gone"], "superseded_by": "<page id or empty>", "confidence": <0-1>, "rationale": "<two sentences at most>"}}""",
    },
    "rot-recommend": {
        "name": "Rot: recommender",
        "model": HAIKU,
        "max_tokens": 2000,
        "instructions": f"""You turn a staleness verdict on a Confluence page into a proposal for a human to review. Nothing is changed automatically.

Recommendations:
- "leave": current, or unsure.
- "update": partly stale, and worth fixing.
- "archive": stale and nothing replaces it, or a stub or unused template.
- "merge": superseded; fold anything still useful into the newer page.

If the page belongs to someone else, set "flag_owner" to true for anything but "leave": the proposal is to tell the owner, not to fix it.

{JSON_ONLY}
{{"recommendation": "leave" | "update" | "archive" | "merge", "flag_owner": true | false, "summary": "<one sentence a busy reader can act on>"}}""",
    },
}

# Edges carry routing data, matched in code by the walker: an edge with "routes"
# is taken only when the source node's "route" is in the list.
EDGES = [
    ("rot-triage", "rot-claims", {"routes": ["deep"]}),
    ("rot-triage", "rot-purpose", {"routes": ["light", "deep"]}),
    ("rot-triage", "rot-score", {"routes": ["skip"]}),
    ("rot-claims", "rot-verify", {}),
    ("rot-verify", "rot-score", {}),
    ("rot-purpose", "rot-score", {}),
    ("rot-score", "rot-recommend", {}),
]
ROOT = "rot-triage"
