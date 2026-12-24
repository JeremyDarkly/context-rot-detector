# Page-type taxonomy

**Version:** v3, 2026-12-23
**Runtime source:** AgentControl prompt snippet `page-taxonomy` in project `context-rot-bot-jmcgee`. Classifier prompts read the snippet; this doc explains it. Change both together and bump the version.

**Jev is the exception.** Jev's questions are `classifiers` on a judge variation, not a prompt, so they can't include the snippet. The type descriptions in its `enum` criteria have to be kept in step with the snippet by hand, or by a script that writes them through the REST API. Every type's description must be unique, because Jev returns the description of the type it picked, not the type's key.

## Why types

What "stale" means depends on what a page is. Old meeting notes aren't wrong, they're just a record. A spec goes stale once the feature ships or the plan changes. A reference page goes stale when its claims stop being true. The page type decides which rot checks run and how strict the rubric is.

## How to classify

- Give each page **one primary type**: what the page is *for*, not what it's *about*. Every page in scope is about AgentControl, so topic never decides the type.
- Add **secondary types** only when a substantial part of the page (roughly a third or more) is another type, for example a spec with a long customer-evidence section (`spec` + `research`).
- When torn between two types, use the decision rules below. If they don't settle it, pick the type whose rot checks you'd want run on the page.

## Types

Each type belongs to a **lifecycle**, which is what the scoring mostly uses.

### Living: meant to be kept up to date

Rot means the content is no longer true (micro rot: claims, links, owners, names).

| Type | What it is | Typical signs |
|---|---|---|
| `reference` | Durable facts about how something works, or answers to recurring questions | Permissions references, data-handling answers for security questionnaires, feature matrices, "What is X?" explainers |
| `enablement` | Material for the field or sales teams to use with customers | Battlecards, demo guides, call prep, POV kits, use-case lists, positioning write-ups for a capability |
| `hub` | A landing page whose main job is to point to other pages | Resource centers, "one stop shop" pages, directories, curated space overviews |
| `template` | A blank or unfilled structure | "PRD template", "customer conversation template", a default space overview still holding placeholder text, an empty "Untitled" draft. Never filled in means already rotten: archive |

### Snapshot: true as of a date

Rot means the page is no longer useful or has been superseded, never that it's "wrong". Judge it by age and by whether a newer page replaced it.

| Type | What it is | Typical signs |
|---|---|---|
| `meeting-notes` | A record of one meeting or one instance of a recurring sync | Dated title, attendees, agenda, action items, minutes |
| `research` | Evidence gathered at a point in time | Customer evidence, interview lists, survey results, market or competitive analysis, situation assessments, account conversations |
| `decision-record` | A decision, or a request for one, and its reasoning | DACI, go/no-go, request to fund |
| `opinion` | An essay or pitch arguing a point of view or a direction | Perspective pieces, "why X", reflections, vision docs, pitches for a new direction, field diaries |

### Time-bound: tied to a project or period

Rot means the period ended, the project shipped or stopped, or a newer version exists.

| Type | What it is | Typical signs |
|---|---|---|
| `spec` | A description of something to build, detailed enough to build from | PRD, PRD-lite, requirements, prototype write-ups |
| `launch` | Material for announcing or rolling out something built | Launch briefs, run-of-show, launch blog posts, launch messaging |
| `tracking` | Plans, goals and progress for a period | Roadmaps, goals and targets, release plans, SitReps, status reports, metrics snapshots, check-ins |

### Other

| Type | What it is | Rot means |
|---|---|---|
| `personal-admin` | About one person | Onboarding docs, working preferences, leave plans. Rot: the person or role changed |
| `stub` | No content of its own beyond a title or a link | A page whose body is only a link or a one-line pointer. Already rotten: archive |

## Decision rules

- **Meeting with decisions in it:** `meeting-notes`. Use `decision-record` only when recording the decision is the page's purpose.
- **Strategy docs:** `tracking` if they set goals or targets for a period; `opinion` if they argue a direction without a period.
- **Pitches and vision docs:** `opinion` if they argue for a direction or for building something, even with phases or a product sketch. `spec` only when the page specifies what to build: requirements, scope, a PRD or PRD-lite.
- **`hub` vs `reference`:** `hub` if it's mostly links or lists of other pages; `reference` if the substance is on the page.
- **`enablement` vs `reference`:** `enablement` if the audience is the field or sales teams; `reference` otherwise. Use-case and positioning write-ups for a capability are `enablement`, even when written for an internal audience.
- **Explainers:** "What is X?" pages are `reference`, even when written with a point of view.
- **`launch` vs `spec`:** `spec` describes what to build; `launch` is about announcing or rolling out what was built.
- **Recurring reviews and syncs:** each dated instance (a strategy and execution review, a weekly sync, a monthly review) is `meeting-notes`, even when its content is goals, status and roadmap. `tracking` is the standing plan or tracker that gets updated over time.
- **`research` vs `decision-record`:** `decision-record` when the page records a decision or asks for one (DACI, go/no-go, request to fund). A situation assessment that weighs a hypothesis is `research`, even when it ends with a recommendation.
- **Investigations:** a page that tracks an investigation (account conversations, interviews and what came of them) is `research`. `tracking` is for the plans and progress of delivery work.
- **Metrics pages:** `tracking` if it reports progress or status for a period; `research` if it's an analysis answering a question.
- **Space overview pages and empty drafts:** `template` if they hold only default or placeholder content, or nothing; `hub` if someone curated the links.

## To revisit

v3 follows the hand labels where v2 followed the models. These calls are the least settled:

- **`stub` vs `template`.** In the first 45 labels no page uses `stub`: empty drafts and unfilled default pages are labeled `template`, so v3 narrows `stub` to pages that are only a link or a title. In the held-out set, an unfilled personal-space overview is labeled `personal-admin` + `stub`, and all four models call it `template`. Settle what an unfilled page is.
- **Demo guides.** v1–v3 list demo guides under `enablement`, but a held-out demo guidebook is labeled `reference`, and all four models said `enablement`. Either the label or the listed example should change.
- **Pitches: `opinion` vs `spec`.** All four models call vision docs and pitches `spec`; the labels call them `opinion`. It matters for rot: `opinion` is a snapshot, judged by whether it was superseded, and `spec` is time-bound, judged by whether the project shipped or stopped.
- **Build-vs-partner pages.** The labels split them: one build-vs-partner page is `decision-record`, another (a situation assessment ending in a recommendation) is `research`. v3's situation-assessment rule moved the first to `research` for all four models. Find what separates the two, or accept one type for both.
- **Meetings with decisions.** One label (a recurring team meeting marked `decision-record`) goes against the `meeting-notes` rule. The rule stays for now.
- **Overfitting.** The v2 and v3 rules were written from the same labeled pages they're scored on. Judge them on a random sample of pages labeled afterwards, not on these.

## Where the types came from

A draft built from the titles of the 183 in-scope pages, checked against an unsupervised clustering of the page text and structure (`experiments/cluster_pages.py`). The types that come from templates (meeting notes, PRDs, launch briefs, hubs, space overview stubs) separated cleanly on their own. Roadmaps, status reports and release plans clustered together, so `plan` and `status-report` became `tracking`. Free-form prose (research, strategy, enablement, opinion) didn't separate by structure, so those types depend on the classifier and on these decision rules.

## Changelog

- **v3** (2026-12-23): follows the hand labels where v2 followed the models. Keeps v2's rule for recurring reviews. Pitches and vision docs become `opinion`, with `spec` for pages that specify a build. Situation assessments and investigations are `research`. Unfilled pages and empty drafts are `template`, and `stub` narrows to link-only pages. New rules for explainers and use-case write-ups. Open questions are under "To revisit".
- **v2** (2026-12-23): from the first classifier pilot, where all four models agreed with each other but not with the labels on 7 of 37 pages. New rules for recurring reviews (`meeting-notes`), `research` vs `decision-record`, and trackers. Sharper rules for pitches (`spec` over `opinion` and `enablement`), and for `template` vs `stub`. No types added or removed.
- **v1** (2026-12-23): first version. 13 types in 3 lifecycles plus "other".
