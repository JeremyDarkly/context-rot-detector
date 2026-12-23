# Page-type taxonomy

**Version:** v1, 2026-12-23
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
| `reference` | Durable facts about how something works, or answers to recurring questions | Permissions references, data-handling answers for security questionnaires, feature matrices |
| `enablement` | Material for the field or sales teams to use with customers | Battlecards, demo guides, call prep, POV kits, use-case lists |
| `hub` | A landing page whose main job is to point to other pages | Resource centers, "one stop shop" pages, directories, curated space overviews |
| `template` | A blank structure meant to be copied | "PRD template", "customer conversation template" |

### Snapshot: true as of a date

Rot means the page is no longer useful or has been superseded, never that it's "wrong". Judge it by age and by whether a newer page replaced it.

| Type | What it is | Typical signs |
|---|---|---|
| `meeting-notes` | A record of one meeting or one instance of a recurring sync | Dated title, attendees, agenda, action items, minutes |
| `research` | Evidence gathered at a point in time | Customer evidence, interview lists, survey results, market or competitive analysis |
| `decision-record` | A decision or recommendation and its reasoning | DACI, go/no-go, build-vs-partner, request to fund |
| `opinion` | An essay arguing a point of view | Perspective pieces, "why X", reflections, thought pieces |

### Time-bound: tied to a project or period

Rot means the period ended, the project shipped or stopped, or a newer version exists.

| Type | What it is | Typical signs |
|---|---|---|
| `spec` | A description of something to build | PRD, PRD-lite, requirements, prototype write-ups, one-pagers proposing a build |
| `launch` | Material for announcing or rolling out something built | Launch briefs, run-of-show, launch blog posts, launch messaging |
| `tracking` | Plans, goals and progress for a period | Roadmaps, goals and targets, release plans, SitReps, status reports, metrics snapshots, check-ins |

### Other

| Type | What it is | Rot means |
|---|---|---|
| `personal-admin` | About one person | Onboarding docs, working preferences, leave plans. Rot: the person or role changed |
| `stub` | Little or no real content | Untitled drafts, default space overviews, a page whose title is just a link. Already rotten: archive |

## Decision rules

- **Meeting with decisions in it:** `meeting-notes`. Use `decision-record` only when recording the decision is the page's purpose.
- **Strategy docs:** `tracking` if they set goals or targets for a period; `opinion` if they argue a direction without a period.
- **One-pagers:** `spec` if they propose building something; `opinion` if they argue a point of view.
- **`hub` vs `reference`:** `hub` if it's mostly links or lists of other pages; `reference` if the substance is on the page.
- **`enablement` vs `reference`:** `enablement` if the audience is the field or sales teams; `reference` otherwise.
- **`launch` vs `spec`:** `spec` describes what to build; `launch` is about announcing or rolling out what was built.
- **Metrics pages:** `tracking` if it reports progress or status for a period; `research` if it's an analysis answering a question.
- **Space overview pages:** `stub` if they hold only default content; `hub` if someone curated the links.

## Where the types came from

A draft built from the titles of the 183 in-scope pages, checked against an unsupervised clustering of the page text and structure (`experiments/cluster_pages.py`). The types that come from templates (meeting notes, PRDs, launch briefs, hubs, space overview stubs) separated cleanly on their own. Roadmaps, status reports and release plans clustered together, so `plan` and `status-report` became `tracking`. Free-form prose (research, strategy, enablement, opinion) didn't separate by structure, so those types depend on the classifier and on these decision rules.

## Changelog

- **v1** (2026-12-23): first version. 13 types in 3 lifecycles plus "other".
