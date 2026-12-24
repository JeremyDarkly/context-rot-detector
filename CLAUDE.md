# context-rot-bot

Scans documents written by me and a few colleagues (Confluence first, Drive later) and judges whether each one has gone stale: is it still useful and valid? Built as an Agent management agent graph, as a proving ground for multi-agent patterns on LaunchDarkly and as field demo material.

Tracking card: JMCGEE-81 (https://launchdarkly.atlassian.net/browse/JMCGEE-81)

## Ground rules

- **Read-only.** Nothing writes back to Confluence, Drive or Jira. Output is a list of proposals for me to review.
- **Never print, log or commit secrets.** No tokens in code, `.env`, command arguments, test fixtures or debug output. Don't use `curl -v` or `set -x` on authenticated calls.
- **Never commit fetched content.** `inventory.jsonl`, page bodies and run outputs contain internal pages, including other people's. They stay gitignored.
- **Runs locally** until the scoring is trustworthy against the labeled baseline. Scheduling (GitHub Actions) comes later.

## Auth

### Confluence (working)

- Scoped Atlassian API token, read-only classic scopes: `search:confluence`, `read:confluence-content.all`, `read:confluence-content.summary`, `read:confluence-space.summary`, `read:confluence-user`. No granular scopes, so use the **v1** endpoints.
- Stored in macOS Keychain under service `confluence-rot-token`.
  - Python: `keyring.get_password("confluence-rot-token", os.environ["USER"])`
  - curl: pass credentials on stdin with `-K -` and `<<< "user = \"$EMAIL:$(security find-generic-password -s confluence-rot-token -w)\""`
  - Re-storing: the interactive `security ... -w` prompt truncates input at 128 characters, and the token is longer. Pass the value with `-w "$TOKEN"` from a variable instead.
- Base URL for scoped tokens: `https://api.atlassian.com/ex/confluence/$CLOUD_ID` (not the site URL). Basic auth with `email:token`.
- The token expires; renewal is tracked in JMCGEE.
- If the API returns "not permitted to use Confluence", the credentials were rejected and the request fell back to anonymous. Check the token and email first.

### Drive (open)

Not started. Waiting on IT for whether I can use an Internal OAuth client in a company GCP project (`drive.readonly`, desktop flow), or Glean API access as an alternative for both sources. Avoid domain-wide delegation.

### Other secrets

All in the macOS Keychain, account `$USER`: `ld-sdk-key`, `ld-api-token` (LaunchDarkly REST), `typesafe-api-key`. Bedrock uses an AWS SSO profile, so no key. Use the `Administrator-…` profile, as the other demo repos do; the `BedrockDemoEngineer` role has no `bedrock:InvokeModel`. On that account Sonnet 5.6 fails with an AWS Marketplace subscription error, so the pilot uses Sonnet 5.5. Newer Claude models on Bedrock reject `temperature`.

### Keychain prompts

- Code reads secrets only through `context_rot.secrets.get()`, which caches each one per process.
- To check that a secret exists, use `security find-generic-password -s <service> -a "$USER"` **without** `-w`. That doesn't prompt and doesn't expose the value.
- The project's Python is uv's `cpython-3.12.14` (`~/.local/share/uv/python/.../bin/python3.12`). Click **Always Allow** the first time each item prompts for it. "Allow" lasts for one run only. A Python upgrade changes the binary and brings the prompts back once.

### Config

`.env` (gitignored) holds non-secrets only: `CLOUD_ID`, `EMAIL`, `LD_PROJECT_KEY`, `LD_ENVIRONMENT_KEY`, `AWS_PROFILE`, `AWS_REGION`.

## Scope

Pages created by me or five colleagues:

| Person | Account ID |
|---|---|
| me | `currentUser()` |
| Marek Poliks | `712020:b317fa59-e7fe-41fb-bb1d-575fefb85047` |
| Eric Pietrowicz | `712020:199beea5-f2d5-4a80-92b5-22ef57edce87` |
| Paul Loeb | `712020:43f81961-31b0-49a7-9336-5422e39f825d` |
| Gautam Baghel | `712020:c86d8492-c5ba-4d90-994e-12003ae330b8` |
| Kirsten Ealy | `712020:bad80cde-0f00-42ca-a45c-695fd886791d` |

```
type = page AND (creator = currentUser() OR creator in ("712020:b317fa59-e7fe-41fb-bb1d-575fefb85047", "712020:199beea5-f2d5-4a80-92b5-22ef57edce87", "712020:43f81961-31b0-49a7-9336-5422e39f825d", "712020:c86d8492-c5ba-4d90-994e-12003ae330b8", "712020:bad80cde-0f00-42ca-a45c-695fd886791d"))
```

183 pages as of 2026-12-23. Results only include pages I have permission to view.

Endpoints:
- Inventory: `GET /wiki/rest/api/search?cql=...&limit=50&expand=content.history,content.history.lastUpdated,content.space,content.version`. CQL search **ignores `start`** (it returns the same first page forever); page by passing the `cursor` from `_links.next` until there is no `next`.
- Body: `GET /wiki/rest/api/content/{id}?expand=body.storage,version`

## Architecture

- **Sources** sit behind one interface: `list_docs()` and `get_content(doc_id)`. Confluence first; Drive, Jira or Glean plug in later without touching the graph.
- **Inventory is plain code, not an agent.** List, fetch metadata, dedupe, snapshot to `inventory.jsonl`.
- **The graph runs through the LaunchDarkly AI SDK** (`graph()`), with every agent defined as an agent config in Agent management. Don't hardcode prompts or models in this repo; that's the point of the exercise.
- **Micro vs macro rot:** micro is claim-level (wrong versions, renamed features, broken links, departed owners, closed tickets described as open). Macro is purpose-level (project ended, audience gone, superseded). Superseded-doc detection is likely the most valuable output.
- Graph shape:
  1. Triage (cheap model): skip / light check / deep check
  2. Per doc, in parallel: claim extraction → claim verification against the reference corpus (micro rot), and a purpose check including a search for newer docs that supersede it (macro rot)
  3. Scoring: micro + macro under the rubric
  4. Recommender: archive / update / merge into another doc / leave alone
- **Rubric** is versioned config (an Agent management prompt snippet) read by the scoring nodes, not an agent of its own.
- **Page types:** 13 types in 3 lifecycles (living, snapshot, time-bound) plus other, defined in [docs/taxonomy.md](docs/taxonomy.md). At runtime they come from the Agent management prompt snippet `page-taxonomy`. Change both together and bump the version.
- **Judges:** node-level on claim verification, graph-level on the final per-doc verdict.
- For other people's pages, the recommendation is "flag to the owner", not "fix".

## Evaluation

- Baseline: hand labels in `~/context-rot-data/labels.json` (outside the repo; `ROT_DATA_DIR` overrides it), made with `uv run rot-label`, with a backup on every start. Type for all pages; rot for a subset. Only 4 of the 183 pages are mine, so the rot subset includes colleagues' pages, mixing old and recent.
- Every prompt or model change in Agent management gets measured against the baseline before it counts.
- Run results are kept (JSON or SQLite, gitignored) so rot scores can be tracked over time.

## Dependencies

Dependabot opens weekly PRs (LaunchDarkly packages grouped apart from the rest), and CI runs pytest with no secrets. Keep tests runnable without Keychain, `.env` or network (CI sets only placeholder `LD_PROJECT_KEY`/`LD_ENVIRONMENT_KEY`, which `ld_api` reads at import). Check locally from a copy outside the repo: `find_dotenv` walks up, so worktrees pick up the main checkout's `.env`. A LaunchDarkly SDK bump gets a local `rot-run` smoke test before merging; see [README.md](README.md#dependency-updates).

## Learnings

In [README.md](README.md#learnings). Read them before tuning prompts or judges. The README's Roadmap and this list should match.

## Next up

1. ~~Port the bash inventory loop to a Python `confluence` source module and write the snapshot~~ (done: `uv run rot-inventory`)
2. Label all pages for type, and a subset for rot, with `uv run rot-label` ([docs/labeling.md](docs/labeling.md))
3. ~~Compare page-type classifiers against the labels~~ (done: Jev, `page-type-jev`, is the typing step. On a random held-out 15 under taxonomy v3 it scored 73% vs 53–60% for Haiku/Sonnet/Opus, at $0.009 per 183 pages. Write-up with all the numbers: [docs/type-classifier-pilot.md](docs/type-classifier-pilot.md). Scripts: `experiments/type_pilot_*.py`)
4. ~~Define the reference corpus and the first rubric version~~ (done, first cut: public docs searched locally + site-wide Confluence search; rubric v1 in [docs/rubric.md](docs/rubric.md), snippet `rot-rubric`)
5. ~~Triage, then the per-doc fan-out~~ (done, first cut: `uv run rot-setup`, `rot-run`, `rot-report`; see [docs/agent-graph.md](docs/agent-graph.md))
6. Rescore the rot labels from the report's queue (partly done 2026-12-24: the 16 pages where the Glean run disagreed, 7 statuses changed. The control run's disagreements and the "paused" banner pages still need a pass)
7. ~~Judges: node-level on `rot-verify`, graph-level on the verdict~~ (done: `uv run rot-judge-setup`, `rot-judge`; see [docs/agent-graph.md](docs/agent-graph.md#judges). The verdict judges catch 4 of 5 false alarms but find no missed rot, which needs better retrieval)
8. ~~Evidence outside Confluence~~ (done, as a stopgap: `rot-run --glean-cache` reads `~/context-rot-data/evidence/glean/<page_id>.json`, filled by a Claude session through the Glean connector. Recall 42% → 69%, precision 71% → 64%, but the relabel favored Glean. Direct connection blocked on TechOps, issue #10)
9. ~~Label a fresh held-out batch blind and run it with and without the Glean cache~~ (done 2026-12-24: 20 pages in `~/context-rot-data/batches/heldout-1224.json`, runs `heldout-control-1224` and `heldout-glean-1224`. No Glean gain: recall 67% without, 50% with, precision 57% vs 60%, one page apart)
10. ~~Run all 183 pages~~ (done 2026-12-24: run `full-1224`, $7.81, 54 flagged, precision 85% and recall 61% on the 62 labeled pages). Next: work the proposals list. No more rescore rounds unless a change needs measuring; `--glean-cache` stays off by default
11. Later: direct Glean connection (and Glean as a source), Drive, scheduled runs
