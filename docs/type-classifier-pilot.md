# Page-type classifier pilot

Which model should type each page: TypeSafe Jev, or a general LLM? Run on 2026-12-23 against the hand labels. **Result: Jev is the typing step** (`page-type-jev`).

## Setup

- **Task:** pick one primary type per Confluence page from the 13-type taxonomy ([taxonomy.md](taxonomy.md)). Every model gets the same page input: title, space, headings, macro names, then up to 8,000 characters of text.
- **Models**, all served from AgentControl through the LaunchDarkly AI SDK:
  - `page-type-jev` (judge mode): TypeSafe Jev 1.16, one enum classifier whose options come from the `page-taxonomy` snippet.
  - `page-type-llm` (completion mode) on Bedrock: Haiku 5.5, Sonnet 5.5 (stands in for 5.6, which is blocked by a Marketplace error on this account) and Opus 5.6, each reading the same snippet and replying with JSON.
- **Scores:**
  - *strict*: the primary type matches the label's primary.
  - *lenient*: the primary type matches the label's primary or one of its secondaries.
  - *macro-F1*: averaged over types, so rare types count as much as common ones.
- **Cost** is priced from the LaunchDarkly model catalog, for all 183 pages. Latency is per page.

## Development set: 37–45 labels, three taxonomy versions

The taxonomy was revised twice using these pages, so these numbers are optimistic. The held-out check below is the one to trust.

| Taxonomy | Labels | Jev | Haiku 5.5 | Sonnet 5.5 | Opus 5.6 |
|---|---|---|---|---|---|
| v1 | 37 | 70% / 76% / 0.63 | 68% / 73% / 0.60 | 68% / 76% / 0.64 | 70% / 76% / 0.65 |
| v2 | 45 | 62% / 73% / 0.57 | 62% / 73% / 0.59 | 62% / 73% / 0.59 | 60% / 71% / 0.58 |
| v3 | 45 | 73% / 84% / 0.78 | 76% / 82% / 0.72 | 71% / 84% / 0.70 | 80% / 89% / 0.79 |

Each cell is strict / lenient / macro-F1.

- **v1 → v2:** the rules were rewritten to match where the models agreed with each other against the labels. The labels were kept as they were, so scores fell. That was the wrong direction: the labels define the task.
- **v2 → v3:** the rules were rewritten to follow the labels instead, and every model improved.
- The 95% intervals on 45 pages are wide: Jev 73% is 59–84%, Opus 80% is 66–89%. On this set the four models are indistinguishable.

### Cost and latency (v3, 183 pages)

| | Jev | Haiku 5.5 | Sonnet 5.5 | Opus 5.6 |
|---|---|---|---|---|
| Cost, all 183 pages | **$0.009** | $0.10 | $1.64 | $3.10 |
| Relative to Jev | 1× | 11× | 180× | 340× |
| Median latency | **0.15s** | 1.89s | 0.83s | 1.38s |
| p95 latency | **0.22s** | 2.80s | 3.03s | 2.51s |
| Tokens in / out per page | 2,423 / 116 | 3,621 / 265 | 3,621 / 93 | 3,621 / 46 |

Jev bills input tokens only, and its input is smaller because it doesn't need the JSON instructions. Haiku's output is larger because it thinks before answering.

### Calibration (v3, strict accuracy by stated confidence)

| Model | conf < 0.6 | 0.6–0.8 | 0.8–0.95 | ≥ 0.95 |
|---|---|---|---|---|
| Jev | 50% of 8 | 0% of 3 | 60% of 10 | **96% of 24** |
| Haiku 5.5 | 40% of 5 | 67% of 21 | 94% of 17 | 100% of 2 |
| Sonnet 5.5 | 0% of 8 | 69% of 13 | 95% of 22 | 100% of 2 |
| Opus 5.6 | 50% of 4 | 33% of 9 | 95% of 19 | 100% of 13 |

Jev's confidence is the selected option's probability. Its top bucket is large and reliable; below 0.95 it is close to a coin flip.

## Held-out check: 15 random pages

Fifteen pages drawn at random (seed 20261223) from pages that had no label yet, then labeled blind, without seeing any prediction. Taxonomy v3, no changes after labeling.

| | Jev | Haiku 5.5 | Sonnet 5.5 | Opus 5.6 |
|---|---|---|---|---|
| Strict | **11/15 (73%)** | 8/15 (53%) | 9/15 (60%) | 9/15 (60%) |
| 95% interval | 48–89% | 30–75% | 36–80% | 36–80% |
| Lenient | 11/15 | 8/15 | 9/15 | 9/15 |

The 15 labels cover 11 of the 13 types; the most common is tracking, with 3.

**Page by page against each LLM:**

| vs | Only Jev right | Only the LLM right | Two-sided p (sign test) |
|---|---|---|---|
| Haiku 5.5 | 3 | 0 | 0.25 |
| Sonnet 5.5 | 2 | 0 | 0.50 |
| Opus 5.6 | 2 | 0 | 0.50 |

No LLM got a page right that Jev got wrong. With 15 pages, though, the gap isn't statistically significant.

**Combinations tried:**

| Approach | Strict |
|---|---|
| Jev alone | **11/15** |
| Jev when confidence ≥ 0.9, else Opus | 9/15 |
| Majority vote of all four | 9/15 |

When Jev was at 0.9 confidence or above, it was right on 9 of 11 pages; below that, 2 of 4. Handing the low-confidence pages to Opus made things worse, not better.

## Decision

Jev is the typing step. It scored at least as well as every LLM on the held-out pages, and better on the point estimate. It's 11–340× cheaper and about 5–12× faster. The accuracy gap is within noise at this sample size; cost and latency decide it.

Its confidence is worth keeping. At 0.95 or above it was right 96% of the time on the development set. A low score marks a page whose type is worth a second look, but not one to hand to an LLM.

## Caveats

- Small samples: 45 development labels and 15 held out, all from one labeler.
- The development set shaped taxonomy v3. Only the held-out 15 are untouched.
- Sonnet 5.5 stands in for 5.6. LLM prompts weren't tuned beyond the shared snippet and a JSON reply format.
- Taxonomy boundaries still under question are listed under "To revisit" in [taxonomy.md](taxonomy.md).

## Reproduce

```
uv run --group experiments python experiments/type_pilot_setup.py     # configs in AgentControl
uv run --group experiments python experiments/type_pilot_run.py       # predictions -> runs/type_pilot/
uv run --group experiments python experiments/type_pilot_report.py v3 # report-v3.md
uv run --group experiments python experiments/type_pilot_compare.py v2 v3
```

Predictions, reports and the held-out page list stay in `runs/type_pilot/` (gitignored, since they name internal pages).
