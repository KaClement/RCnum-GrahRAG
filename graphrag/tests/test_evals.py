"""Evaluation helpers (no endpoint, no model): thresholds, dev-set generation details, answer checks."""

from collections import Counter

from rcnum_graphrag.evals import report
from rcnum_graphrag.evals.answers import cost, style_ok
from rcnum_graphrag.evals.devset import _keywords, french_date


def test_thresholds_minimums_and_maximums():
    metrics = {"keywords": {"recall@10": 0.85, "errors": 0}, "all": {"cost_per_question": 0.01}}
    limits = {"keywords": {"recall@10": 0.9, "max_errors": 0}, "all": {"max_cost_per_question": 0.005},
              "count": {"correct": 0.5}}  # fmt: skip
    failures = report.check(metrics, limits)
    assert failures == [
        "keywords.recall@10 = 0.85 < 0.9",
        "all.cost_per_question = 0.01 > 0.005",
        "count.correct: missing",
    ]


def test_committed_thresholds_cover_both_evaluations():
    assert set(report.thresholds("retrieval")) == {"surname_variant", "place_variant", "person_name", "keywords"}
    assert {"objet", "count", "out_of_scope", "all"} <= set(report.thresholds("answers"))


def test_french_date_and_rare_keywords():
    assert french_date("1546-02-01") == "1er février 1546" and french_date("1548-12-14") == "14 décembre 1548"
    df = Counter({"procureurs": 30, "jussy": 2, "chastel": 5})
    assert _keywords("Les procureurs de Jussy au chastel", df) == ["jussy", "chastel"]


def test_answer_checks():
    assert style_ok("Le Conseil tient 18 séances en mars 1548.")
    assert not style_ok("The council met 18 times in March 1548.")
    assert not style_ok("Le Conseil décide, selon la requête SPARQL, que les biens sont rendus.")
    assert not style_ok("**Le Conseil** décide que les biens sont rendus.")
    usage = {"input_tokens": 1_000_000, "output_tokens": 1_000_000}
    assert cost(usage, "claude-haiku-5-5") == 0.60
