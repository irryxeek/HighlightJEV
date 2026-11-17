"""Scope, unchanged SVH importance rubric, and query-conditioned transfer contracts."""

import json

import pytest

from highlightjev.tg_qv_mr_context import (
    DISPLAY,
    FIELDS,
    OPTIONS,
    RULES,
    VERSION,
    check_plan,
    questions,
    select_rows,
)
from highlightjev.tg_svh_context import questions as svh_questions


def rows():
    return [
        {
            "key": f"{ds}_{i}",
            "dataset": ds,
            "shard": i % 2,
            "source_video": "shared" if ds == "qv" else str(i),
            "query": f"Person {i} opens a box." if ds == "qv" else "Highlight of this video.",
            "query_condition": f"Person {i} opens a box." if ds == "qv" else "Highlight of this video.",
        }
        for ds in ("qv", "mrhisum")
        for i in range(20)
    ]


def test_all_forty_cases_no_success_filter_and_exactly_two_hundred_choice_queries():
    original = rows()
    selected = select_rows(original)
    assert [r["key"] for r in selected] == [r["key"] for r in original]
    assert [sum(r["shard"] == i for r in selected) for i in range(2)] == [20, 20]
    all_q = [q for row in selected for q in questions(row)]
    assert len(all_q) == len({q["id"] for q in all_q}) == 200
    assert all(q["task"] == "choice" and q["options"] == list(OPTIONS) for q in all_q)
    assert all(r["formal_questions"] == 5 and not r["reuse_tg"] for r in selected)
    with pytest.raises(ValueError):
        select_rows(original[:-1])
    with pytest.raises(ValueError):
        select_rows(original[:-1] + [original[0]])


def test_importance_rubric_exactly_matches_svh_without_new_rules():
    request = "Highlight of this soccer video."
    before = svh_questions(
        {"dataset": "svhighlights", "sport": "soccer", "query_condition": request, "key": "old"}
    )
    after = questions({"dataset": "qv", "query": request, "query_condition": request, "key": "new"})
    assert [{k: v for k, v in q.items() if k != "id"} for q in after] == [
        {k: v for k, v in q.items() if k != "id"} for q in before
    ]


def test_query_conditioned_weights_do_not_collapse_shared_qv_video_or_read_metrics():
    a, b = rows()[:2]
    assert a["source_video"] == b["source_video"]
    assert questions(a)[0]["query"] != questions(b)[0]["query"]
    for row in (a, b, rows()[-1]):
        assert questions(row | {"GT_AP": 100, "dimension_APs": [1, 2, 3, 4, 5]}) == questions(row)
        for q in questions(row):
            assert json.dumps(row["query_condition"]) in q["query"]
            assert "not a timestamp search" in q["query"]
    assert [q["query"] for q in questions(rows()[-1])] == [q["query"] for q in questions(rows()[-2])]


@pytest.mark.parametrize("ds", ["qv", "mrhisum"])
def test_changed_task_request_fails_closed(ds):
    row = next(r for r in rows() if r["dataset"] == ds)
    with pytest.raises(ValueError):
        questions(row | {"query_condition": "changed"})
    with pytest.raises(ValueError):
        questions(row | {"dataset": "other"})


def test_fixed_resource_and_scope_contract_excludes_tg_retries_and_new_sampling(tmp_path):
    fixed = dict.fromkeys(FIELDS, "original")
    old = fixed | {"cases": rows()}
    (tmp_path / "scope.json").write_text(json.dumps(old))
    spec = fixed | {
        "reference_root": str(tmp_path),
        "version": VERSION,
        "cases": select_rows(old["cases"]),
        "execution_authorized": True,
        "formal_new_questions": 200,
        "max_attempts": 200,
        "diagnostic_new_questions": 0,
        "retries": 0,
        "control_model_calls": 0,
        "new_TG_calls": 0,
        "max_logical_input_tokens": 200 * 24576,
        "max_worker_starts": 2,
        "max_concurrent_gpus": 2,
        "max_worker_seconds": 900,
        "max_gpu_seconds": 1800,
        "max_cpu_workers": 4,
        "max_attempts_per_shard": [100, 100],
        "prompt_spec": {"options": list(OPTIONS), "definitions": RULES, "display": DISPLAY},
    }
    check_plan(spec)
    for patch in (
        {"max_attempts": 201},
        {"retries": 1},
        {"new_TG_calls": 1},
        {"control_model_calls": 1},
        {"max_frames": 1024},
        {"model": "new"},
        {"cases": spec["cases"][::-1]},
        {"max_worker_starts": 3},
        {"execution_authorized": False},
    ):
        with pytest.raises(ValueError):
            check_plan(spec | patch)
