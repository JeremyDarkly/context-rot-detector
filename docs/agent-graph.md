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

Once the configs exist, AgentControl owns the prompts and models; `nodes.py` is only the starting point. Results, proposals and reports go to `runs/rot/<run id>/` (gitignored).

## Judges

| Judge | Grades | How it runs | Where the score goes |
|---|---|---|---|
| `rot-verify-judge` | Each claim verdict against the passages `rot-verify` was given | Attached to `rot-verify` v1 at 100% sampling; `run_node` runs it on every verify call | Metric `$ld:ai:judge:rot-verify-judge`, and `nodes.rot-verify.judges` in results.jsonl |
| `rot-verdict-judge` | The final status only, under the same `rot-rubric` snippet the scorer reads | `uv run rot-judge runs/rot/<run id>` over a finished run, so older runs can be judged too | Metric `$ld:ai:judge:rot-verdict-judge`, and `judges.jsonl` + `judges.md` in the run folder |
| `rot-reasons-judge` | Yes or no: is every micro and macro reason backed by the evidence | Same `rot-judge` call | Metric `$ld:ai:judge:rot-reasons-judge`, same files |

```
uv run rot-judge-setup              # all three judges, and the attachment (idempotent; --overwrite, --sampling)
uv run rot-judge runs/rot/<run id>  # --data-root if inventory.jsonl and runs/cache are elsewhere
```

All three are Sonnet 5.5 judge configs in messages mode. Their prompts give criteria only and end with `{{message_history}}`, where the SDK adds the `{score, reasoning}` format. The REST API calls an attached judge `judgeConfigKey`; the evaluated config the SDK reads calls it `key`. The verify judge adds one Sonnet call per deep page (about $0.03).

`judges.md` sorts the labeled pages by kind of mistake (agree, false alarm, missed rot, other) and counts the low scores (0.5 or below) in each.

**Results on run `labeled-v3-family` (2026-12-24, 43 labeled pages: 5 false alarms, 7 missed rot, 2 other):**

| Judges | Cost | False alarms scored low | Missed rot scored low | Correct verdicts scored low | Low scores that are real mistakes |
|---|---|---|---|---|---|
| v1: one judge grading status, reasons and recommendation together | $0.55 | 3 of 5 | 1 of 7 | 7 of 29 | 42% |
| v2: status judge alone | | 3 of 5 | 1 of 7 | 3 of 29 | 57% |
| v2: status or reasons judge low | $0.79 | 4 of 5 | 1 of 7 | 4 of 29 | 56% |

- These are counts of 5, 7 and 29 pages, so one page moves a rate a lot. Read them as direction, not as numbers to tune against.
- The judges are a false-alarm check. Together they catch 4 of the 5 pages wrongly flagged, so they can screen flagged pages before you read them.
- They don't find missed rot, and aren't expected to: the evidence was never retrieved, and the judges see only what the scorer saw. Recall has to come from retrieval (sibling pages, Slack, Jira).
- v1's prompt put "around 0.5" on any small flaw, so correct verdicts scored as low as wrong ones. Splitting status from reasons, and making the reasons judge strictly yes or no, cut that noise from 7 to 4.
- Some low scores on correct verdicts are worth a look as labels: the status judge called one partly-stale PRD stale. And 2 low reasons scores sit on correct statuses with an unsupported reason, which counts as a real error, but this table can't show it.
