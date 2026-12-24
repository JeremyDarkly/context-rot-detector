# Rot rubric

**Version:** v3 (fitted to the same 43 labels as v2: needs a held-out check)

The scoring node reads this as the AgentControl prompt snippet `rot-rubric`. `rot-setup` pushes the block below to the snippet and creates a new snippet version when the text changes. The status, reason and recommendation keys match the labeler's (`src/context_rot/labeling/store.py`), so runs can be scored against the labels.

```rubric
Judge whether a Confluence page is still right: whether someone reading it today, for what it says it is, would be misled. Whether the page is finished, old or still needed is a separate question, answered by the recommendation, not by the status.

The key question: has the situation the page describes moved on, and does the page say so?
- A page that is an accurate record and is clearly marked as one is current: it is dated by its own title or content (a Q2 roadmap, dated meeting notes), or it carries a banner saying the project is paused, ended, or superseded.
- A page that describes an effort, plan, partnership, feature or process as ongoing, when that has since paused, ended, changed or been renamed, and the page doesn't say so, is partly-stale. The usual fix is a status note or a short update, so a reader isn't misled.
- A page that is wrong in substance, or has been replaced as the answer to the same question, is stale.

Lifecycles:
- living (reference, enablement, hub, template): meant to stay true. Wrong facts, renamed features, dead links, a story that has moved on, or a newer replacement make it rot. Age alone does not.
- snapshot (meeting-notes, research, decision-record, opinion): records a moment. A dated record is current. It rots when what it says is still being pursued, decided or recommended has since changed (a paused project, a partnership that moved on, a decision revisited) and the page gives no sign of it, or when a newer page answers the same question.
- time-bound (spec, launch, tracking): serves a project or period. A record dated by its period (a past quarter's roadmap or tracker) is current. A spec or launch page for a project that paused, ended or was renamed, with no note saying so, is partly-stale.
- other (personal-admin, stub): personal admin is the owner's business: current. A stub or blank template has no claims to be wrong: current. Whether to archive it is the recommendation's job.

Statuses:
- current: right as it stands, for what it is.
- partly-stale: mostly right, but the situation has moved on without the page saying so, or some of it would mislead a reader today.
- stale: wrong in substance, or a newer page has replaced it.
- unsure: you can't tell without context you don't have. Prefer this to guessing.

Micro reasons (claim level):
- wrong-facts: facts, numbers or versions contradicted by the evidence.
- renamed: features or products that have been renamed.
- broken-links: dead or moved links.
- departed-owner: owner or named people have moved on.
- stale-tickets: closed tickets or finished work described as open.

Macro reasons (purpose level):
- superseded: a newer page replaces it as the answer to the same question, for the same reader. Name the page.
- project-ended: the project shipped, paused, stopped or ended, and the page doesn't say so.
- period-ended: the period is over, and the page still presents itself as the current plan.
- audience-gone: nobody it was written for still needs it.

Rules:
- Report only the reasons that make the page partly-stale or stale. On a current page, report none.
- A banner saying a project is paused, or that the page is no longer the source of truth, makes the page an accurate record: current, unless the content is also wrong.
- A later period's roadmap or tracker does not supersede an earlier period's: each records its own period.
- Signs the situation moved on: newer candidate pages on the same effort, later dates elsewhere, a paused or ended status in related pages. Weigh them; one weak sign is not enough.
- Only report a micro reason backed by a contradicted claim, with evidence. "Unverifiable" is not "wrong".
- A related page is not a replacement.
- One minor wrong fact on an otherwise good page is partly-stale, not stale.
- An old date alone is never a reason.
- When the evidence is thin, say current or unsure, not stale.
```

## Results on the 43 rot-labeled pages

Each version run once over the same pages (2026-12-24 labels, 10 of them rescored), with the full-text docs corpus. 10 of the 43 labels are partly-stale or stale, so each of those pages is worth 10 points of recall. Runs vary a little between repeats.

| Rubric | Exact status | Needs attention or not | Precision | Recall | Pages flagged | Cost |
|---|---|---|---|---|---|---|
| v1 | 51% | 62% | 37% | 70% | 20 | $1.40 |
| v2 | 74% | 76% | 50% | 20% | 4 | $1.45 |
| v3 | 72% | 74% | 43% | 30% | 8 | $1.52 |
| v3 + page family | 67% | 71% | 38% | 30% | 9 | $1.61 |

v1 flagged too much: finished, dated or paused pages. v2 and v3 fixed that but miss most labeled pages whose situation moved on without saying so. The pipeline rarely has evidence that a project paused or a partnership changed: that knowledge lives in sibling pages, Slack or Jira, not in the page or the public docs.

Adding the page's family (parent, siblings, children, with the start of each) didn't move recall. In the one project where siblings carry a "paused" banner, every page also carries it, and the labels split: two such pages are labeled current and three partly-stale, with identical banners. The pipeline calls all five current. Those three labels are worth a rescore before reading more into recall.

## Changelog

- **v3** (2026-12-24): adds the line v2 lost: a page whose situation has moved on (project paused or ended, partnership or story changed, feature renamed) and doesn't say so is partly-stale; a dated record or one with a banner is current. From the notes on the 8 labeled pages v2 missed. Scoring now also sees the top of the page, where banners are.
- **v2** (2026-12-24): status now means "would this mislead a reader today", not "is this page done". Ended periods, ended or paused projects and blank templates are current; only reasons that make a page stale get reported; a later period's roadmap doesn't supersede an earlier one. From 10 rescored labels, all unchanged, where v1 called 9 current pages stale.
- **v1** (2026-12-23): first draft, written from the taxonomy's lifecycles and the labeler's vocabulary.
