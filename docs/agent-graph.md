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

## As built

| Node | Model | Does |
|---|---|---|
| `rot-triage` (root) | Haiku 5.5 | Routes `skip` / `light` / `deep` |
| `rot-claims` | Sonnet 5.5 | Up to 8 checkable claims, each with a docs query |
| `rot-verify` | Sonnet 5.5 | Supported / contradicted / unverifiable, from retrieved docs passages only |
| `rot-purpose` | Sonnet 5.5 | Macro reasons and superseded-by, from site-wide candidates |
| `rot-score` | Sonnet 5.5 | Final status and reasons under the `rot-rubric` snippet |
| `rot-recommend` | Haiku 5.5 | leave / update / archive / merge, and flag-to-owner for colleagues' pages |

Edges: triage → claims (`deep`), triage → purpose (`light`, `deep`), triage → score (`skip`), claims → verify → score, purpose → score, score → recommend. Corpus retrieval runs in code inside the input builders (`src/context_rot/pipeline/run.py`), not as nodes.

```
uv run rot-setup                    # snippet, six configs, graph (idempotent; --overwrite to reset prompts)
uv run rot-run --labeled            # or --pages ID,ID, or --limit N --seed S
uv run rot-report runs/rot/<run id> # report.md: rescore queue, agreement, disagreements
```

Once the configs exist, AgentControl owns the prompts and models; `nodes.py` is only the starting point. Results, proposals and reports go to `runs/rot/<run id>/` (gitignored). Judges aren't wired yet.

## Reference corpus

| Source | Good for | Access today |
|---|---|---|
| Public LaunchDarkly docs (`launchdarkly.com/docs/llms.txt`, 995 pages as markdown; `sitemap.xml` has `lastmod`) | Micro rot in product claims: renamed features, old APIs, changed behaviour | Public, no auth |
| Confluence CQL search, whole site | Macro rot: newer pages on the same topic, by anyone | Existing read-only token |
| The inventory itself | Superseded by a newer page from the same six authors | Have it |
| Glean (Confluence, Slack, Jira, Drive, docs) | Both, and the broadest | Not at runtime: API access is waiting on IT |
| Jira | Tickets described as open that are now closed | Needs a Jira read scope; the token is Confluence-only |

Start with the public docs and Confluence search. Add Glean when it's approved.
