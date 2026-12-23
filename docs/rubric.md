# Rot rubric

**Version:** v1 (draft, not yet checked against the labels)

The scoring node reads this as the AgentControl prompt snippet `rot-rubric`. `rot-setup` pushes the block below to the snippet and creates a new snippet version when the text changes. The status, reason and recommendation keys match the labeler's (`src/context_rot/labeling/store.py`), so runs can be scored against the labels.

```rubric
Judge whether a Confluence page is still useful and valid today. Staleness depends on what the page is for, so read its type and lifecycle first.

Lifecycles:
- living (reference, enablement, hub, template): meant to stay true. Age without updates is a warning sign; wrong facts are rot.
- snapshot (meeting-notes, research, decision-record, opinion): records a moment. Not stale because it is old or because things changed afterwards. It rots only if it is presented as current, or if nobody could still use it.
- time-bound (spec, launch, tracking): serves a project or period. Once the project ships or ends, or the period is over, it is usually done: project-ended or period-ended, not wrong.
- other (personal-admin, stub): personal admin is the owner's business, so lean current. A stub has no content of its own and is a candidate to archive; so is a blank template nobody uses.

Statuses:
- current: still useful and valid as it stands.
- partly-stale: still useful, but some of it is out of date.
- stale: no longer useful as it stands.
- unsure: you can't tell without context you don't have. Prefer this to guessing.

Micro reasons (claim level):
- wrong-facts: facts, numbers or versions contradicted by the evidence.
- renamed: features or products that have been renamed.
- broken-links: dead or moved links.
- departed-owner: owner or named people have moved on.
- stale-tickets: closed tickets or finished work described as open.

Macro reasons (purpose level):
- superseded: a newer page replaces it. Name the page.
- project-ended: the project shipped, stopped or ended.
- period-ended: the period it covers is over.
- audience-gone: nobody it was written for still needs it.

Rules:
- Only report a micro reason backed by a contradicted claim, with evidence. "Unverifiable" is not "wrong".
- Only report "superseded" if a candidate page covers the same purpose, is newer, and would serve the same reader. A related page is not a replacement.
- One minor wrong fact on an otherwise good page is partly-stale, not stale.
- An old date alone is never a reason.
- When the evidence is thin, say current or unsure, not stale.
```

## Changelog

- **v1** (2026-12-23): first draft, written from the taxonomy's lifecycles and the labeler's vocabulary.
