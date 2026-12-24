# context-rot-bot

Finds internal documents that have gone stale.

context-rot-bot scans pages written by a small group of authors (Confluence first, Google Drive later) and judges whether each one is still useful and still true. For every page it returns a proposal: **archive**, **update**, **merge into another doc**, or **leave alone**. A person reviews the proposals; the bot changes nothing.

It is also a proving ground for multi-agent patterns on LaunchDarkly Agent management, and serves as field demo material. Tracking card: [JMCGEE-81](https://launchdarkly.atlassian.net/browse/JMCGEE-81).

> **Status:** early. The repo holds the design and guardrails; no runnable code yet. See [Roadmap](#roadmap).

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
- **No fetched content in the repo.** Inventories, page bodies, labels and run outputs contain internal pages, including other people's. They are gitignored (`inventory.jsonl`, `runs/`, `labels/`, `*.sqlite`).
- **Other people's pages get flagged, not fixed.** The recommendation for a colleague's page is "flag to the owner".
- **Local only** until scoring is trustworthy against the labeled baseline.

## How it works

```mermaid
flowchart LR
    S[Sources<br/>Confluence · Drive · …] --> I[Inventory<br/>plain code]
    I --> T[Triage<br/>skip · light · deep]
    T --> C[Claim extraction] --> V[Claim verification<br/>micro rot]
    T --> P[Purpose check +<br/>supersession search<br/>macro rot]
    V --> SC[Scoring<br/>rubric]
    P --> SC
    SC --> R[Recommender<br/>archive · update · merge · leave]
```

- **Sources** share one interface, `list_docs()` and `get_content(doc_id)`, so new sources (Drive, Jira, Glean) plug in without touching the graph.
- **Inventory** is plain code, not an agent: list, fetch metadata, dedupe, snapshot to `inventory.jsonl`.
- **The agent graph** runs through the LaunchDarkly AI SDK (`graph()`). Every agent is an agent config in Agent management: prompts and models live in LaunchDarkly, not in this repo.
- **The rubric** is versioned config (an Agent management prompt snippet) read by the scoring nodes.
- **Judges** sit on claim verification (node level) and on the final per-doc verdict (graph level).

## Setup

Requires macOS (for Keychain).

### Configuration

Copy the example and fill in the two non-secret values:

```bash
cp .env.example .env
```

| Variable | Meaning |
|---|---|
| `CLOUD_ID` | Atlassian cloud ID for the site |
| `EMAIL` | Atlassian account email used for Basic auth |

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

Pages created by the repo owner and four colleagues, selected by a CQL `creator` filter (the account IDs are in [CLAUDE.md](CLAUDE.md)). Results only include pages the token's user can view. 161 pages as of 2026-12-23.

## Evaluation

- **Baseline:** 20–30 pages from across all five authors, hand-labeled as rotted or not, and why, mixing old and recent.
- Every prompt or model change in Agent management is measured against the baseline before it counts.
- Run results are kept locally (JSON or SQLite, gitignored) to track rot scores over time.

## Roadmap

1. Port the inventory loop to a Python `confluence` source module and write the snapshot
2. Build the labeling workflow for the baseline set
3. Define the reference corpus and the first rubric version
4. Inventory + triage, then the per-doc fan-out
5. Later: Drive source, scheduled runs (GitHub Actions)
