"""Judges on the rot graph: one on claim verification, two on the final verdict.

- `rot-verify-judge` is attached to the `rot-verify` variation in AgentControl.
  `run_node` runs it on every verify call, sends its score as the metric
  `$ld:ai:judge:rot-verify-judge`, and `rot-run` keeps its score and reasoning
  in results.jsonl under `nodes.rot-verify.judges`.
- `rot-verdict-judge` grades the per-page status alone, and `rot-reasons-judge`
  checks, yes or no, that every reason given has evidence behind it. The graph
  is walked in code, so nothing runs them automatically: `rot-judge` runs both
  over a finished run folder, which also works on runs made before they existed.

The prompts here are starting values for `rot-judge-setup`; once the judges
exist, AgentControl owns them. Judge prompts give criteria only and end with
`{{message_history}}`: the SDK supplies the {score, reasoning} format there.
Usage:
    uv run rot-judge runs/rot/<run id>
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .nodes import GRAPH_KEY, RUBRIC_REF, SONNET

VERIFY_JUDGE = "rot-verify-judge"
VERDICT_JUDGE = "rot-verdict-judge"  # the status
REASONS_JUDGE = "rot-reasons-judge"
JUDGED_NODE = "rot-verify"  # the node VERIFY_JUDGE is attached to
LOW_SCORE = 0.5  # at or below this, the judge is saying the step got it wrong
JUDGE_CONCURRENCY = 4

JUDGES: dict[str, dict[str, Any]] = {
    VERIFY_JUDGE: {
        "name": "Rot judge: claim verification",
        "model": SONNET,
        "max_tokens": 2000,
        "criteria": """You review the work of a claim verifier. It was given claims from an internal Confluence page, each with passages retrieved from the current public LaunchDarkly docs, and gave each claim a verdict: supported, contradicted or unverifiable.

Judge only whether each verdict follows from the passages it was given:
- "contradicted" is right only when a quoted passage clearly says otherwise (a feature renamed, a behaviour changed, a version replaced). A contradiction without a quote, or one that rests on the verifier's own knowledge of the product, is the worst error: it makes a good page look stale.
- "supported" is right only when a passage actually addresses the claim and agrees.
- "unverifiable" is right when the passages don't settle the claim, and always for claims about people, tickets and links. Choosing it when the evidence is thin is correct, not a failure.

Score 1 when every verdict follows from the evidence. Take off a lot for each unfounded "contradicted", less for each unfounded "supported", and a little for an "unverifiable" where a passage plainly settles the claim. Score 0 when most verdicts are unfounded. In the reasoning, name the claims you disagree with.

{{message_history}}""",
    },
    VERDICT_JUDGE: {
        "name": "Rot judge: verdict status",
        "model": SONNET,
        "max_tokens": 2000,
        "criteria": """You check the staleness status given to an internal Confluence page. You get what the scorer saw (the page's type, dates and top, the triage route, claim checks, the purpose check and candidate pages from a site-wide search), then its verdict.

The status was meant to follow this rubric:

@@RUBRIC@@

Judge the status only: current, partly-stale, stale or unsure. Ignore the recommendation, the summary and how the rationale is worded; another check covers the reasons. Ask what status the rubric gives for this evidence, and whether the verdict's status is that one.

Score 1 when it is. Score 0 when the evidence supports a different status, and name that status in the reasoning. Use a value in between only when the evidence honestly fits two statuses, not for small flaws elsewhere in the verdict.

{{message_history}}""",
    },
    REASONS_JUDGE: {
        "name": "Rot judge: verdict reasons",
        "model": SONNET,
        "max_tokens": 2000,
        "criteria": """You check whether each staleness reason given for an internal Confluence page is backed by the evidence. You get what the scorer saw (the page's type, dates and top, the triage route, claim checks, the purpose check and candidate pages from a site-wide search), then its verdict, whose "micro" and "macro" lists hold the reasons.

A reason is supported only when:
- wrong-facts or renamed: a claim check marked it contradicted, with quoted evidence. "Unverifiable" is not "wrong".
- broken-links, departed-owner or stale-tickets: the checks or the page show it directly.
- superseded: a newer candidate serves the same purpose for the same reader and would replace the page. A related page is not a replacement.
- project-ended or period-ended: the page, its dates or the candidates show the effort or the period is over.
- audience-gone: the evidence shows nobody it was written for still needs it.

Score 1 when every reason is supported, or when there are no reasons. Score 0 when any reason is unsupported. Give no score in between. In the reasoning, name each unsupported reason and what is missing.

{{message_history}}""",
    },
}

VERDICT_JUDGES = [VERDICT_JUDGE, REASONS_JUDGE]  # run by rot-judge over a finished run


def criteria(key: str, rubric_ref: str) -> str:
    """A judge's prompt, with the rubric reference swapped in."""
    return JUDGES[key]["criteria"].replace(RUBRIC_REF, rubric_ref)


def judge_summary(judge_results: Mapping[str, Any] | None) -> dict[str, dict[str, Any]] | None:
    """JudgeResult objects from `run_node` as plain JSON: score, reasoning and tokens per judge."""
    if not judge_results:
        return None
    out = {}
    for key, j in judge_results.items():
        usage = getattr(j, "usage", None)
        out[key] = {"score": getattr(j, "score", None), "reasoning": getattr(j, "response", ""),
                    "usage": {"input": getattr(usage, "input", 0), "output": getattr(usage, "output", 0)}}
    return out


def verdict_input(rec: Mapping[str, Any], doc: Mapping[str, Any] | None, page_top: str | None) -> str:
    """What the scorer saw, rebuilt from a results.jsonl record."""
    nodes = rec.get("nodes") or {}
    t = rec.get("type") or {}
    d = doc or {}

    def parsed(key: str) -> Any:
        return (nodes.get(key) or {}).get("parsed")

    parts = {"triage": parsed("rot-triage"),
             "claim_checks": (parsed("rot-verify") or {}).get("checks"),
             "purpose_check": parsed("rot-purpose"),
             "candidate_pages": rec.get("candidates") or None}
    header = (f"Run date: {rec.get('run_id', '')[:8]}\n"
              f"Page type: {t.get('primary')} (lifecycle: {t.get('lifecycle')})\n"
              f"Created: {d.get('created')}\nLast modified: {d.get('last_modified')}\n"
              f"Owner: {'me' if rec.get('mine') else 'a colleague'}\n")
    top = f"\nTop of the page:\n{page_top[:1500]}\n" if page_top else ""
    return (f"{header}{top}\nChecks:\n"
            + json.dumps({k: v for k, v in parts.items() if v is not None}, indent=1))


def verdict_output(rec: Mapping[str, Any]) -> str:
    return json.dumps(rec.get("verdict") or {}, indent=1)


MISTAKES = ["agree", "false alarm", "missed rot", "other"]


def mistake(pred: str | None, gold: str | None) -> str:
    """How the pipeline's status differs from the label."""
    if pred == gold:
        return "agree"
    if gold == "current" and pred in ("partly-stale", "stale"):
        return "false alarm"
    if pred == "current" and gold in ("partly-stale", "stale"):
        return "missed rot"
    return "other"  # unsure on either side, or partly-stale vs stale


def score_of(row: Mapping[str, Any], key: str) -> float | None:
    s = ((row.get("judges") or {}).get(key) or {}).get("score")
    return s if isinstance(s, (int, float)) else None


def is_low(row: Mapping[str, Any], keys: list[str]) -> bool:
    return any((s := score_of(row, k)) is not None and s <= LOW_SCORE for k in keys)


def summarize(rows: list[dict[str, Any]], records: Mapping[str, dict], labels: Mapping[str, Any],
              keys: list[str]) -> dict[str, Any]:
    """For the judges in `keys` taken together (low if any is low): how many of each kind of
    mistake they score low, and how many low scores land on a real mistake.

    A judge that scores false alarms low can screen flagged pages without labels; no judge
    that reads the scorer's evidence is expected to find missed rot.
    """
    scored = [r for r in rows if all(score_of(r, k) is not None for k in keys)]
    kinds = {m: {"n": 0, "low": 0} for m in MISTAKES}
    for r in scored:
        gold = ((labels.get(r["page_id"]) or {}).get("rot") or {}).get("status")
        if not gold:
            continue
        m = mistake((records[r["page_id"]].get("verdict") or {}).get("status"), gold)
        kinds[m]["n"] += 1
        kinds[m]["low"] += is_low(r, keys)
    low = sum(v["low"] for v in kinds.values())
    wrong_low = low - kinds["agree"]["low"]
    means = {k: statistics.mean(score_of(r, k) for r in scored) if scored else None for k in keys}
    return {"n": len(rows), "scored": len(scored), "failed": len(rows) - len(scored), "means": means,
            "kinds": kinds, "low": low, "precision": wrong_low / low if low else None}


def _fmt(x: float | None, pct: bool = False) -> str:
    if x is None:
        return "n/a"
    return f"{x:.0%}" if pct else f"{x:.2f}"


def judge_cost(rows: list[dict[str, Any]]) -> float:
    from .run import cost_of

    return sum(cost_of(JUDGES[k]["model"], j.get("usage", {}).get("input", 0), j.get("usage", {}).get("output", 0))
               for r in rows for k, j in (r.get("judges") or {}).items() if k in JUDGES)


def render(run_name: str, rows: list[dict], records: Mapping[str, dict],
           labels: Mapping[str, Any], inventory: Mapping[str, dict]) -> str:
    sets = [([k], f"`{k}`") for k in VERDICT_JUDGES] + [(VERDICT_JUDGES, "either")]
    sums = [(name, summarize(rows, records, labels, keys)) for keys, name in sets]
    first = sums[-1][1]
    out = [f"# Verdict judges on run {run_name}", "",
           f"Graded {first['scored']} of {first['n']} verdicts ({first['failed']} with a failed judge call), "
           f"${judge_cost(rows):.2f}. A score at or below {LOW_SCORE} counts as the judge saying the verdict is wrong.", "",
           "## Which mistakes does a low score find?", "",
           "Labeled pages by how the pipeline's status differs from your label, and how many each judge scored low.", "",
           "| judge | mean | " + " | ".join(MISTAKES) + " | low scores that are real mistakes |",
           "|---|---|" + "---|" * len(MISTAKES) + "---|"]
    for name, s in sums:
        mean = " / ".join(_fmt(v) for v in s["means"].values())
        cells = " | ".join(f"{s['kinds'][m]['low']} of {s['kinds'][m]['n']}" for m in MISTAKES)
        out.append(f"| {name} | {mean} | {cells} | {_fmt(s['precision'], True)} |")
    out += ["", "The `agree` column is low scores on verdicts that match your label: either judge noise "
            "or a label worth rescoring. Missed rot is not expected to score low: its evidence was never retrieved.", "",
            "## Low scores", "", "| page | label → pipeline | kind | " + " | ".join(VERDICT_JUDGES) + " | reasoning |",
            "|---|---|---|" + "---|" * len(VERDICT_JUDGES) + "---|"]
    low_rows = sorted((r for r in rows if is_low(r, VERDICT_JUDGES)),
                      key=lambda r: min(score_of(r, k) if score_of(r, k) is not None else 1 for k in VERDICT_JUDGES))
    for r in low_rows:
        rec, d = records[r["page_id"]], inventory.get(r["page_id"], {})
        gold = ((labels.get(r["page_id"]) or {}).get("rot") or {}).get("status")
        pred = rec["verdict"]["status"]
        why = " / ".join(((r["judges"].get(k) or {}).get("reasoning") or "") for k in VERDICT_JUDGES
                         if (score_of(r, k) or 0) <= LOW_SCORE)
        why = why.replace("|", "/").replace("\n", " ")[:300]
        scores = " | ".join(_fmt(score_of(r, k)) for k in VERDICT_JUDGES)
        out.append(f"| [{d.get('title', r['page_id'])}]({d.get('url', '')}) | {gold or 'unlabeled'} → {pred} "
                   f"| {mistake(pred, gold) if gold else ''} | {scores} | {why} |")
    failed = [r for r in rows if any(score_of(r, k) is None for k in VERDICT_JUDGES)]
    if failed:
        out += ["", "## Judge failures", ""] + [f"- {r['page_id']}: {sorted(set(VERDICT_JUDGES) - set(r.get('judges') or {}))}"
                                                for r in failed]
    return "\n".join(out) + "\n"


def _page_top(data_root: Path, doc: Mapping[str, Any] | None, page_id: str) -> str | None:
    from .page_types import page_input

    cache = data_root / "runs/cache/bodies" / f"{page_id}.json"
    if not doc or not cache.exists():
        return None
    return page_input(doc, json.loads(cache.read_text())["body"])


async def judge_run(args: argparse.Namespace) -> Path:
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    from launchdarkly_ai_server import init_client, run_judges, shutdown

    from .. import secrets
    from ..llm import bedrock_handlers
    from .run import labels_path

    run_dir: Path = args.run_dir
    data_root: Path = args.data_root
    records = {r["page_id"]: r for r in map(json.loads, (run_dir / "results.jsonl").read_text().splitlines())}
    records = {k: r for k, r in records.items() if not r.get("error") and r.get("verdict")}
    inv_path = data_root / "inventory.jsonl"
    inventory = ({d["id"]: d for d in map(json.loads, inv_path.read_text().splitlines())}
                 if inv_path.exists() else {})
    labels = json.loads(labels_path().read_text())["labels"] if labels_path().exists() else {}

    await init_client({"sdkKey": secrets.get(secrets.LD_SDK_KEY)})
    handlers = bedrock_handlers()
    ctx = {"kind": "user", "key": "rot-run"}
    sem = asyncio.Semaphore(JUDGE_CONCURRENCY)
    rows: list[dict[str, Any]] = []

    async def one(page_id: str) -> None:
        rec = records[page_id]
        doc = inventory.get(page_id)
        async with sem:
            res = await run_judges(
                config={"judgeConfiguration": {"judges": [{"key": k, "samplingRate": 1} for k in VERDICT_JUDGES]}},
                user_context=ctx, handler=handlers[0], handlers=handlers,
                user_input=verdict_input(rec, doc, _page_top(data_root, doc, page_id)),
                llm_response=verdict_output(rec),
                base_track_data={"runId": str(uuid.uuid4()), "configKey": GRAPH_KEY, "variationKey": "",
                                 "version": 1, "graphKey": GRAPH_KEY},
                graph_key=GRAPH_KEY,
            )
        # run_judges logs and swallows a failed judge, so a missing key means that judge failed.
        row = {"page_id": page_id, "run_id": rec.get("run_id"), "judges": judge_summary(res) or {}}
        rows.append(row)
        print(f"  [{len(rows)}/{len(records)}] {page_id}: "
              + ", ".join(f"{k.removeprefix('rot-').removesuffix('-judge')} {_fmt(score_of(row, k))}"
                          for k in VERDICT_JUDGES), flush=True)

    print(f"judging {len(records)} verdicts in {run_dir}")
    try:
        await asyncio.gather(*(one(i) for i in sorted(records)))
    finally:
        await shutdown()
    rows.sort(key=lambda r: r["page_id"])
    with (run_dir / "judges.jsonl").open("w") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    (run_dir / "judges.md").write_text(render(run_dir.name, rows, records, labels, inventory), encoding="utf-8")
    s = summarize(rows, records, labels, VERDICT_JUDGES)
    print(f"{s['low']} low, {s['failed']} failed, ${judge_cost(rows):.2f}  ->  {run_dir / 'judges.md'}")
    return run_dir


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the verdict judges over a finished rot run.")
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--data-root", type=Path, default=Path("."),
                    help="folder holding inventory.jsonl and runs/cache (default: here)")
    asyncio.run(judge_run(ap.parse_args()))


if __name__ == "__main__":
    main()
