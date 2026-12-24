# Rot rubric

**Version:** v2 (checked against 43 labels, 10 of them rescored)

The scoring node reads this as the AgentControl prompt snippet `rot-rubric`. `rot-setup` pushes the block below to the snippet and creates a new snippet version when the text changes. The status, reason and recommendation keys match the labeler's (`src/context_rot/labeling/store.py`), so runs can be scored against the labels.

```rubric
Judge whether a Confluence page is still right: whether someone reading it today, for what it says it is, would be misled. Whether the page is finished, old or still needed is a separate question, answered by the recommendation, not by the status.

Lifecycles:
- living (reference, enablement, hub, template): meant to stay true. Wrong facts, renamed features, dead links or a newer replacement make it rot. Age alone does not.
- snapshot (meeting-notes, research, decision-record, opinion): records a moment, and stays right as a record of that moment. Not stale because it is old, because the project was paused or ended, or because things changed afterwards. It rots only if a newer page has replaced it as the answer to the same question (for example a later decision reversing it), or if it presents itself as the current state and is wrong.
- time-bound (spec, launch, tracking): serves a project or period. When the project ships, pauses or ends, or the period is over, the page is still a correct record of it: current, not stale.
- other (personal-admin, stub): personal admin is the owner's business: current. A stub or blank template has no claims to be wrong: current. Whether to archive it is the recommendation's job.

Statuses:
- current: right as it stands, for what it is.
- partly-stale: mostly right, but some of it would mislead a reader today.
- stale: would mislead a reader today: it is wrong, or a newer page has replaced it.
- unsure: you can't tell without context you don't have. Prefer this to guessing.

Micro reasons (claim level):
- wrong-facts: facts, numbers or versions contradicted by the evidence.
- renamed: features or products that have been renamed.
- broken-links: dead or moved links.
- departed-owner: owner or named people have moved on.
- stale-tickets: closed tickets or finished work described as open.

Macro reasons (purpose level):
- superseded: a newer page replaces it as the answer to the same question, for the same reader. Name the page.
- project-ended: the project shipped, stopped or ended, and the page still presents it as live.
- period-ended: the period is over, and the page still presents itself as the current plan.
- audience-gone: nobody it was written for still needs it.

Rules:
- Report only the reasons that make the page partly-stale or stale. On a current page, report none, even if its project or period has ended.
- A banner saying a project is paused, or that the page is no longer the source of truth, makes the page an accurate historical record: current, unless the content is also wrong.
- A later period's roadmap or tracker does not supersede an earlier period's: each records its own period.
- Only report a micro reason backed by a contradicted claim, with evidence. "Unverifiable" is not "wrong".
- A related page is not a replacement.
- One minor wrong fact on an otherwise good page is partly-stale, not stale.
- An old date alone is never a reason.
- When the evidence is thin, say current or unsure, not stale.
```

## Changelog

- **v2** (2026-12-24): status now means "would this mislead a reader today", not "is this page done". Ended periods, ended or paused projects and blank templates are current; only reasons that make a page stale get reported; a later period's roadmap doesn't supersede an earlier one. From 10 rescored labels, all unchanged, where v1 called 9 current pages stale.
- **v1** (2026-12-23): first draft, written from the taxonomy's lifecycles and the labeler's vocabulary.
