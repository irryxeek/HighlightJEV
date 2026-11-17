import json
from copy import deepcopy
from pathlib import Path

import pytest

from highlightjev.tg_qv_information import NEW_ARMS, SAFE, VALUE_RULE, questions, select_rows

REFERENCE = Path("/ssd/linyifei/highlightjev/runs/tg_m2m4_qv20_mr20_20261114_v1/scope.json")


def rows():
    return json.loads(REFERENCE.read_text())["cases"]


def test_retains_all_twenty_qv_queries_in_original_order_and_balances_calls():
    source = rows()
    selected = select_rows(source)
    assert [r["key"] for r in selected] == [r["key"] for r in source if r["dataset"] == "qv"]
    assert [sum(r["new_attempts"] for r in selected if r["shard"] == i) for i in (0, 1)] == [20, 20]
    assert all(r["formal_questions"] == 2 for r in selected)


def test_exactly_one_information_sentence_is_added_to_the_wording_control():
    for r in select_rows(rows()):
        control, value = questions(r)
        assert value["query"] == control["query"][: -len(SAFE)] + " " + VALUE_RULE + SAFE
        assert json.dumps(r["query"]) in control["query"]
        assert all(q["task"] == "grounding" for q in (control, value))


def test_no_ground_truth_or_old_scores_enter_the_prompt():
    for row in select_rows(rows()):
        changed = deepcopy(row)
        changed.update(gt=[1, 2], old_AP=99, weights={"information": 1})
        assert questions(row) == questions(changed)


def test_forty_unique_requests_and_two_predeclared_arms():
    q = [v for r in select_rows(rows()) for v in questions(r)]
    assert len(q) == len({v["id"] for v in q}) == 40
    assert NEW_ARMS == ("query_control", "information_keyfacts")


def test_rejects_changed_request_and_mrhisum():
    row = select_rows(rows())[0]
    with pytest.raises(ValueError):
        questions(row | {"query_condition": "different"})
    with pytest.raises(ValueError):
        questions(row | {"dataset": "mrhisum"})


def test_rejects_removed_case_instead_of_favorable_subset():
    with pytest.raises(ValueError):
        select_rows(rows()[:-1])
