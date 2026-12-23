# Agent graph: what the SDK can do, and the plan

Findings from 2026-12-23, against `launchdarkly-ai-server` 1.4.0 (Python).

## What LaunchDarkly agent graphs do

- **Nodes must be agent-mode configs.** Creating a graph with `page-type-jev` as a node failed with: mode "judge" is not allowed as an agent graph node. Jev can't sit inside the graph.
- **Routing is chosen by the model.** In `graph().invoke`, a node with more than one out-edge gets one synthetic `__handoff_<target>` tool per edge, and the model calls one of them. That needs tool calling. The walk follows a single path, one node at a time. Each node's input is the original request plus the previous node's response.
- **The native runners work the same way.** `launchdarkly-ai-openai-agents` (`openai_graph`, `to_openai_agents`) and `launchdarkly-ai-claude-agents` (`claude_graph`, `to_claude_agents`) turn edges into handoffs. I found no Python LangGraph adapter on PyPI. The parallel fan-in tutorial uses LangGraph.
- **`resolve_graph()` is the escape hatch.** It returns the graph definition: `root`, `get_node`, `get_child_nodes`, `edges_from`, `run_node` and `traverse`. `run_node` calls the handler, runs that node's judges and records tracking. Each edge carries a free-form `handoff` JSON. The code-routing tutorial puts `{"route": "..."}` there and matches it in code.

## Plan

LaunchDarkly holds the graph: its nodes, edges, prompts, models and judges. Our code walks it.

```
for each page (outside the graph, bounded concurrency):
  Jev page type -> lifecycle            # judge config, called before the graph
  resolve_graph("rot-graph")
  triage node                           # cheap model: skip / light / deep
  pick out-edges whose handoff.route matches lifecycle + triage
  asyncio.gather(micro branch, macro branch)
     micro: claim extraction -> claim verification (node judge)
     macro: purpose check + superseded search
  scoring node (fan-in, rubric snippet)
  recommender node -> proposal
  graph-level judge on the verdict (called by our code)
```

- One graph run per page. The page loop, retries and the run log stay in code, as in the type pilot.
- Routing is deterministic and fails closed: an unknown route is an error, not a guess.
- Jev runs as a separate judge config call. Its result goes into the graph's input and variables.
- The cost: we write the walker (about 100 lines) and we give up `graph().invoke`'s built-in handoff tracking. `run_node` still tracks each node and runs its judges.

## Reference corpus

| Source | Good for | Access today |
|---|---|---|
| Public LaunchDarkly docs (`launchdarkly.com/docs/llms.txt`, 995 pages as markdown; `sitemap.xml` has `lastmod`) | Micro rot in product claims: renamed features, old APIs, changed behaviour | Public, no auth |
| Confluence CQL search, whole site | Macro rot: newer pages on the same topic, by anyone | Existing read-only token |
| The inventory itself | Superseded by a newer page from the same six authors | Have it |
| Glean (Confluence, Slack, Jira, Drive, docs) | Both, and the broadest | Not at runtime: API access is waiting on IT |
| Jira | Tickets described as open that are now closed | Needs a Jira read scope; the token is Confluence-only |

Start with the public docs and Confluence search. Add Glean when it's approved.
