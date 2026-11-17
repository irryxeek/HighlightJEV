import json
from pathlib import Path

from highlightjev.tg_qv_information import VALUE_RULE as FROZEN_VALUE_RULE
from highlightjev.tg_qv_information_raw import VALUE_RULE, questions, select_rows


def rows():
    p = Path("/ssd/linyifei/highlightjev/runs/tg_m2m4_qv20_mr20_20261114_v1/scope.json")
    return select_rows(json.loads(p.read_text())["cases"])


def test_raw_query_and_existing_information_sentence_are_the_only_text():
    assert VALUE_RULE == FROZEN_VALUE_RULE
    for r in rows():
        assert questions(r)[0]["query"] == r["query"] + " " + FROZEN_VALUE_RULE


def test_twenty_unique_formal_queries_balanced_across_two_workers():
    selected = rows()
    all_questions = [q for r in selected for q in questions(r)]
    assert len(all_questions) == len({q["id"] for q in all_questions}) == 20
    assert [sum(r["new_attempts"] for r in selected if r["shard"] == i) for i in (0, 1)] == [10, 10]
    assert all(q["task"] == "grounding" for q in all_questions)


def test_observed_metrics_cannot_change_the_question():
    for r in rows():
        assert questions(r) == questions(r | {"old_AP": 100, "gt": [1, 0], "choose_dimension": "sensory"})
