<p align="center">
  <img src="docs/assets/rotbot-icon.svg" alt="rotbot, a pixel-art robot chomping a mouldy document" width="160">
</p>

<h1 align="center">context-rot-bot</h1>

<p align="center">
  <em>An Agent management agent graph that hunts down stale docs before they mislead anyone.</em>
</p>

<p align="center">
  <img alt="status" src="https://img.shields.io/badge/status-in%20progress-ffd23f?style=flat-square&labelColor=141a33">
  <img alt="built on" src="https://img.shields.io/badge/built%20on-Agent%20management-5ee0b8?style=flat-square&labelColor=141a33">
  <img alt="mode" src="https://img.shields.io/badge/mode-read--only-8b5cf6?style=flat-square&labelColor=141a33">
  <a href="https://github.com/JeremyDarkly/context-rot-detector/actions/workflows/test.yml"><img alt="tests" src="https://img.shields.io/github/actions/workflow/status/JeremyDarkly/context-rot-detector/test.yml?branch=main&label=tests&style=flat-square&labelColor=141a33"></a>
</p>

context-rot-bot scans pages written by a small group of authors (Confluence first, Google Drive later) and judges whether each one is still useful and still true. For every page it returns a proposal: **archive**, **update**, **merge into another doc**, or **leave alone**. A person reviews the proposals; the bot changes nothing.

It is also a proving ground for multi-agent patterns on LaunchDarkly Agent management, and serves as field demo material. Tracking card: [JMCGEE-81](https://launchdarkly.atlassian.net/browse/JMCGEE-81).

> **Status:** first cut, running locally. Inventory, labeling, page typing, the agent graph and its judges all work end to end. The scores aren't yet trustworthy enough to act on without review: see [Evaluation](#evaluation).

## What "rot" means here

A page can rot in two ways. **Micro rot** is when individual claims in it are no longer true. **Macro rot** is when the page itself no longer has a reason to exist, even if every sentence in it is still accurate.

| | Micro rot | Macro rot |
|---|---|---|
| Level | Individual claims | The page's purpose |
| Examples | Wrong versions, renamed features, broken links, departed owners, closed tickets described as open | Project ended, audience gone, superseded by a newer doc |
| How it's found | Extract claims, verify them against a reference corpus | Purpose check, plus a search for newer docs that replace it |

Superseded-doc detection is expected to be the most valuable output.

## Ground rules

- **Read-only.** Nothing is written back to Confluence, Drive or Jira.
- **No secrets in the repo.** Tokens live in the macOS Keychain, never in code, `.env`, arguments, fixtures or logs.
- **No fetched content in the repo.** Inventories, page bodies, labels and run outputs contain internal pages, including other people's. They are gitignored (`inventory.jsonl`, `runs/`, `*.sqlite`), and the hand labels live outside the repo in `~/context-rot-data/`.
- **Other people's pages get flagged, not fixed.** The recommendation for a colleague's page is "flag to the owner".
- **Local only** until scoring is trustworthy against the labeled baseline.

## How it works

```mermaid
flowchart LR
    S[Sources<br/>Confluence · Drive · …] --> I[Inventory<br/>plain code]
    I --> J[Page type<br/>Jev judge config]
    J --> T[Triage<br/>skip · light · deep]
    T --> C[Claim extraction] --> V[Claim verification<br/>micro rot]
    T --> P[Purpose check +<br/>supersession search<br/>macro rot]
    V --> SC[Scoring<br/>rubric]
    P --> SC
    SC --> R[Recommender<br/>archive · update · merge · leave]
```

- **Sources** share one interface, `list_docs()` and `get_content(doc_id)`, so new sources (Drive, Jira, Glean) plug in without touching the graph.
- **Inventory** is plain code, not an agent: list, fetch metadata, dedupe, snapshot to `inventory.jsonl`.
- **Page type** comes first. TypeSafe Jev sorts each page into one of 13 types in three lifecycles (living, snapshot, time-bound), and the lifecycle steers triage and scoring. See [docs/taxonomy.md](docs/taxonomy.md) and [docs/type-classifier-pilot.md](docs/type-classifier-pilot.md).
- **The agent graph** (`rot-graph`) lives in LaunchDarkly Agent management: six agent configs, their edges and routing. Prompts and models live there, not in this repo. Our code fetches the graph with the AI SDK's `resolve_graph()` and walks it: routing is read from each edge, the two branches run in parallel, and scoring waits for both. See [docs/agent-graph.md](docs/agent-graph.md).
- **The reference corpus** is the public LaunchDarkly docs (searched locally, for claim checks), a site-wide Confluence search (for newer pages that might replace this one), the page's family (its parent, siblings and children, where a "paused" or "done" banner usually shows up first), and optionally a Glean evidence cache: hits from Slack, Jira, Gong, Drive and other apps, filled ahead of time by a Claude session through the approved Glean connector and read with `rot-run --glean-cache`. A direct Glean connection waits on TechOps ([#10](https://github.com/JeremyDarkly/context-rot-bot/issues/10)).
- **The rubric** is versioned config, the `rot-rubric` prompt snippet, read by the scoring node. Source and changelog: [docs/rubric.md](docs/rubric.md).
- **Judges:** `rot-verify-judge` is attached to claim verification and runs on every call. `rot-verdict-judge` (status) and `rot-reasons-judge` (are the reasons backed) grade finished runs.

## Running it

```bash
uv sync
uv run rot-inventory                 # list pages into inventory.jsonl
uv run rot-label                     # label pages at http://127.0.0.1:8765 (docs/labeling.md)
uv run rot-setup                     # rubric snippet, node configs and graph in Agent management
uv run rot-judge-setup               # the three judges
uv run rot-run --labeled             # or --pages ID,ID, or --limit N --seed S
uv run rot-run --labeled --glean-cache  # add cached Glean hits to the purpose check
uv run rot-report runs/rot/<run id>  # agreement with the labels, and a rescore queue
uv run rot-judge runs/rot/<run id>   # verdict judges over the run
```

Each run writes `results.jsonl` and `proposals.md` (one proposal per page, nothing changed) to `runs/rot/<run id>/`. A run over the labeled pages costs about $1.50.

## Dependency updates

Dependabot ([.github/dependabot.yml](.github/dependabot.yml)) opens PRs every Monday: one for the LaunchDarkly packages (`launchdarkly-ai-server`, `launchdarkly-ai-typesafe`, and `launchdarkly-server-sdk` under them), one for everything else, and a monthly one for GitHub Actions. The LD packages are pinned exactly, so their PRs move the pin in `pyproject.toml` as well as `uv.lock`. CI ([.github/workflows/test.yml](.github/workflows/test.yml)) runs the unit tests on each PR with no secrets.

The unit tests don't touch the live graph, so for a LaunchDarkly PR:

1. Check the SDK changelogs for changes to `graph()`/`resolve_graph()`, tracking or judges.
2. Check out the branch and run a small smoke test: `uv sync && uv run rot-run --limit 5 --seed 1`. Both branches should run, scoring should finish and `proposals.md` should be written.
3. If anything looks different, compare with `rot-report` against a recent run before merging. This checks for regressions; it isn't a tuning round.

Everything else can merge on green CI unless it's a major version.

## Setup

Requires macOS (for Keychain).

### Configuration

Copy the example and fill in the non-secret values:

```bash
cp .env.example .env
```

| Variable | Meaning |
|---|---|
| `CLOUD_ID` | Atlassian cloud ID for the site |
| `EMAIL` | Atlassian account email used for Basic auth |
| `LD_PROJECT_KEY`, `LD_ENVIRONMENT_KEY` | The LaunchDarkly project and environment that hold the configs |
| `AWS_PROFILE`, `AWS_REGION` | AWS SSO profile and region for Bedrock (no keys stored) |
| `ROT_DATA_DIR` | Where the hand labels live; defaults to `~/context-rot-data` |

### Other secrets

All in the Keychain, account `$USER`: `ld-sdk-key`, `ld-api-token` (LaunchDarkly REST) and `typesafe-api-key` (Jev). Code reads them only through `context_rot.secrets.get()`, which caches each one per process, so each Keychain item prompts at most once per run.

The models run on Bedrock. The profile needs `bedrock:InvokeModel`. Newer Claude models there reject `temperature`, so leave it unset in Agent management.

### Confluence token

Use a scoped Atlassian API token with these **classic, read-only** scopes:

- `search:confluence`
- `read:confluence-content.all`
- `read:confluence-content.summary`
- `read:confluence-space.summary`
- `read:confluence-user`

Store it in the Keychain under the service `confluence-rot-token`. The token is longer than the 128 characters the interactive `security` prompt accepts, so pass it from a variable:

```bash
security add-generic-password -U -a "$USER" -s confluence-rot-token -w "$TOKEN"
```

Python reads it with `keyring.get_password("confluence-rot-token", os.environ["USER"])`.

Notes:

- Scoped tokens use the gateway base URL `https://api.atlassian.com/ex/confluence/$CLOUD_ID`, not the site URL, and only the **v1** REST endpoints (no granular scopes).
- If the API says you're "not permitted to use Confluence", the credentials were rejected and the request fell back to anonymous. Check the token and email.
- The token expires; renew it and re-store it the same way.

### Google Drive

Not started. Waiting on a decision between an internal OAuth client (`drive.readonly`, desktop flow) and Glean API access for both sources.

## Scope

Pages created by the repo owner and five colleagues, selected by a CQL `creator` filter (the account IDs are in [CLAUDE.md](CLAUDE.md)). Results only include pages the token's user can view. 183 pages as of 2026-12-23.

## Evaluation

- **Baseline:** hand labels made with `uv run rot-label`. 60 pages have a type, and 43 of them, from five of the six authors, also have a rot label (status, reasons, recommendation). Only 10 of those 43 need attention. Labels are semi-reliable and get rescored from each report's queue.
- Every prompt or model change in Agent management is measured against the baseline before it counts. `rot-report` gives exact agreement, precision and recall on "needs attention", and the disagreements.
- **Where it stands (rubric v3, after the 2026-12-24 relabel):** without Glean, 31/43 exact, precision 71%, recall 42%. With the Glean evidence cache, 32/43 exact, precision 64%, recall 69% (5 false alarms, 5 missed rot), about $1.75 a run. The missed rot was mostly evidence that sat outside Confluence. Caveat: the relabel reviewed only the 16 pages where the Glean run disagreed with the labels (7 statuses changed), so the comparison favors Glean; read the recall gain as a direction, not a size. **On a held-out batch labeled blind** (20 pages, 19 with rot labels, 6 needing attention), the gain didn't hold: without Glean, precision 57% and recall 67%; with it, precision 60% and recall 50%, about $0.95 a run each. After a blind rescore of both runs' 9 disagreements (2 statuses changed, one each way): without Glean, precision 71% and recall 83%; with it, precision 80% and recall 67%. Either way the runs are one page apart in each direction, and one page moves recall by 17 points, so this is noise around no clear effect. Per-version numbers: [docs/rubric.md](docs/rubric.md). Judge results: [docs/agent-graph.md](docs/agent-graph.md#judges). Glean runs: [#10](https://github.com/JeremyDarkly/context-rot-bot/issues/10).
- **Full run (2026-12-24, all 183 pages, Glean off):** $7.81, no errors. 54 pages flagged (7 stale, 47 partly-stale), mostly for a project that ended without the page saying so (33) or wrong facts (20); 14 current pages proposed for archiving as blank or unused. Against the 62 rot-labeled pages: precision 85%, recall 61%. Good enough to act on, as a floor rather than a complete list.
- Run results stay local (`runs/`, gitignored), so scores can be tracked over time.

## Learnings

- **The human feedback loop is what improves the prompts: pseudo-RLHF, by hand.** Label blind, run, rescore the disagreements from the report's queue before reading the pipeline's answers, and write a note on why. There's no reward model, but human judgment on the model's mistakes drives each change. Every rubric version came from this loop: v2 from 10 rescored labels where v1 had called 9 current pages stale, and v3 from the notes on the 8 pages v2 missed. The loop also catches the labels' own mistakes: the page-family run found identical "paused" banners labeled two different ways. Keep it blind, and keep writing notes: a note is what turns a disagreement into a rubric line. On a baseline this small, those notes are worth more than the scores.
- **The baseline is too small to optimize against.** 43 rot-labeled pages hold about 10 that need attention, and a single run had 5 false alarms and 7 missed rot. One page moves a rate by 10–20 points, runs vary between repeats, and the labels are semi-reliable. Use it to catch big regressions and to see which kind of mistake dominates, not to tune prompts point by point. Grow the labeled set before fine-tuning.
- **Judges that read the scorer's evidence can't find missed rot.** The verdict judges catch false alarms (unsupported reasons, a status the evidence doesn't back). Missed rot comes from evidence that was never retrieved, so recall has to come from retrieval (sibling pages, Slack, Jira), not from more judging.
- **Keep judges narrow.** A judge that blended status, reasons and recommendation into one score gave correct verdicts the same 0.5 as wrong ones. Splitting status from reasons, with yes/no on the reasons, cut that noise.

## Roadmap

Done, first cut: the Confluence source and inventory, the labeling tool, page typing with Jev, the reference corpus and rubric, the agent graph, judges, and Glean evidence through a cache (its recall gain on the relabeled baseline didn't hold on a blind batch).

Next:

1. Work the proposals list from the full run (`runs/rot/full-1224/proposals.md`), starting with the superseded pairs and the project-ended pages. No more rescore rounds unless a change needs measuring.
2. Leave `--glean-cache` off by default. It costs a hand-filled cache per batch and showed no gain on the blind batch. Revisit if a direct Glean connection makes it free.
3. Glean, properly: a direct connection once TechOps allows one ([#10](https://github.com/JeremyDarkly/context-rot-bot/issues/10)), then as a source as well as evidence. Until then, the cache is filled by hand per batch.
4. Later: Drive source, scheduled runs (GitHub Actions).
