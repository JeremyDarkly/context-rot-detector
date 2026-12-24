import json
from dataclasses import dataclass

from context_rot.pipeline.judges import (
    JUDGES,
    REASONS_JUDGE,
    VERDICT_JUDGE,
    criteria,
    judge_summary,
    mistake,
    render,
    summarize,
    verdict_input,
    verdict_output,
)
from context_rot.pipeline.nodes import RUBRIC_REF


@dataclass
class Usage:
    input: int
    output: int


@dataclass
class FakeJudgeResult:
    usage: Usage
    response: str
    score: float


def test_judge_prompts_are_criteria_only_and_end_with_history():
    for key, spec in JUDGES.items():
        text = spec["criteria"]
        assert text.rstrip().endswith("{{message_history}}"), key
        # The SDK supplies the {score, reasoning} format; a second one makes the judge fail.
        assert '"score"' not in text and "JSON" not in text, key


def test_verdict_judge_reads_the_rubric_snippet():
    ref = "{{snippet.rot-rubric#7}}"
    assert RUBRIC_REF in JUDGES[VERDICT_JUDGE]["criteria"]
    assert ref in criteria(VERDICT_JUDGE, ref) and RUBRIC_REF not in criteria(VERDICT_JUDGE, ref)


def test_judge_summary_is_plain_json():
    out = judge_summary({"rot-verify-judge": FakeJudgeResult(Usage(10, 3), "fine", 0.9)})
    assert out == {"rot-verify-judge": {"score": 0.9, "reasoning": "fine", "usage": {"input": 10, "output": 3}}}
    json.dumps(out)
    assert judge_summary(None) is None and judge_summary({}) is None


RECORD = {
    "page_id": "1", "run_id": "20261224-100000", "mine": False,
    "type": {"primary": "reference", "lifecycle": "living"},
    "nodes": {"rot-triage": {"parsed": {"route": "deep"}},
              "rot-verify": {"parsed": {"checks": [{"claim": "x", "verdict": "contradicted"}]}},
              "rot-purpose": {"parsed": {"macro": []}}},
    "candidates": [{"id": "9", "title": "Newer", "newer": True, "last_modified": "2026-11-01"}],
    "verdict": {"status": "partly-stale", "micro": ["wrong-facts"], "macro": [], "recommendation": "update",
                "flag_owner": True},
}


def test_verdict_input_holds_what_the_scorer_saw():
    text = verdict_input(RECORD, {"created": "2024-01-01", "last_modified": "2025-01-01"}, "BANNER: paused")
    assert "reference" in text and "a colleague" in text and "BANNER: paused" in text
    checks = json.loads(text.split("Checks:\n", 1)[1])
    assert set(checks) == {"triage", "claim_checks", "purpose_check", "candidate_pages"}
    assert json.loads(verdict_output(RECORD))["status"] == "partly-stale"


def test_verdict_input_without_page_or_doc():
    rec = {**RECORD, "nodes": {"rot-triage": {"parsed": {"route": "skip"}}}, "candidates": []}
    checks = json.loads(verdict_input(rec, None, None).split("Checks:\n", 1)[1])
    assert set(checks) == {"triage"}


def test_mistake_kinds():
    assert mistake("current", "current") == "agree"
    assert mistake("stale", "current") == "false alarm"
    assert mistake("current", "partly-stale") == "missed rot"
    assert mistake("unsure", "current") == "other" and mistake("stale", "partly-stale") == "other"


def _rows_and_labels():
    def rec(pid, status):
        return {"page_id": pid, "verdict": {"status": status, "recommendation": "leave"}}

    def row(pid, verdict, reasons):
        js = {}
        if verdict is not None:
            js[VERDICT_JUDGE] = {"score": verdict, "reasoning": "status says"}
        if reasons is not None:
            js[REASONS_JUDGE] = {"score": reasons, "reasoning": "reasons say"}
        return {"page_id": pid, "judges": js}

    records = {p: rec(p, s) for p, s in
               [("a", "current"), ("b", "stale"), ("c", "current"), ("d", "stale"), ("e", "current"), ("f", "current")]}
    labels = {"a": {"rot": {"status": "current"}},       # agree
              "b": {"rot": {"status": "current"}},       # false alarm
              "c": {"rot": {"status": "stale"}},         # missed rot
              "d": {"rot": {"status": "stale"}},         # agree
              "f": {"rot": {"status": "current"}}}       # agree, but a judge failed; e unlabeled
    rows = [row("a", 1, 1), row("b", 1, 0), row("c", 0.9, 1), row("d", 0.2, 1), row("e", 0, 1), row("f", 1, None)]
    return rows, records, labels


def test_summarize_one_judge_and_both():
    rows, records, labels = _rows_and_labels()
    status = summarize(rows, records, labels, [VERDICT_JUDGE])
    assert (status["n"], status["scored"], status["failed"]) == (6, 6, 0)
    assert status["kinds"]["agree"] == {"n": 3, "low": 1}  # d
    assert status["kinds"]["false alarm"] == {"n": 1, "low": 0}
    assert status["precision"] == 0.0  # its only labeled low score is on a verdict that agrees
    both = summarize(rows, records, labels, [VERDICT_JUDGE, REASONS_JUDGE])
    assert (both["scored"], both["failed"]) == (5, 1)  # f lacks a reasons score
    assert both["kinds"]["false alarm"] == {"n": 1, "low": 1}  # caught by the reasons judge
    assert both["kinds"]["missed rot"] == {"n": 1, "low": 0}
    assert both["low"] == 2 and both["precision"] == 0.5


def test_render_lists_low_scores_and_failures():
    rows, records, labels = _rows_and_labels()
    text = render("r1", rows, records, labels, {"b": {"title": "Page B", "url": "u"}})
    assert "[Page B](u) | current → stale | false alarm" in text
    assert "## Judge failures" in text and "- f: ['rot-reasons-judge']" in text
