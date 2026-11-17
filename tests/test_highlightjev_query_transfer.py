"""Paired query transfer, full denominators, and annotator-aware CPU diagnostics."""

import copy
import json

import numpy as np
import pytest

from highlightjev.query_transfer_analysis import comparison
from highlightjev.svh_complementarity import budget_allocation
from highlightjev.tg_query_transfer import (
    EVENTS,
    FIELDS,
    NEW_ARMS,
    SAFE,
    SHORT,
    VERSION,
    check_plan,
    questions,
    select_rows,
)


def rows():
    return [
        {
            "key": f"{ds}_{i}",
            "dataset": ds,
            "shard": i % 2,
            "query": f"Person {i} opens a box." if ds == "qv" else "Highlight of this video.",
            "query_condition": f"Person {i} opens a box." if ds == "qv" else "Highlight of this video.",
        }
        for ds in ("qv", "mrhisum")
        for i in range(20)
    ]


def test_all_original_cases_kept_in_order_and_metrics_never_select_scope():
    original = rows()
    selected = select_rows(original)
    assert [r["key"] for r in selected] == [r["key"] for r in original]
    changed = [r | {"AP": i, "label": i % 2} for i, r in enumerate(original)]
    assert [r["key"] for r in select_rows(changed)] == [r["key"] for r in selected]
    assert [sum(r["shard"] == i for r in selected) for i in range(2)] == [20, 20]
    assert not any(r["reuse_tg"] for r in selected)
    with pytest.raises(ValueError):
        select_rows(original[:-1])
    with pytest.raises(ValueError):
        select_rows(original[:-1] + [original[0]])


def test_160_queries_preserve_qv_request_and_do_not_invent_mr_metadata():
    selected = select_rows(rows())
    all_q = [q for row in selected for q in questions(row)]
    assert len(all_q) == len({q["id"] for q in all_q}) == 160
    for row in selected:
        for arm, q in zip(NEW_ARMS, questions(row), strict=True):
            assert q["task"] == "grounding" and "options" not in q
            assert q["id"].endswith(arm) and q["query"].endswith(SAFE)
            if row["dataset"] == "qv":
                assert json.dumps(row["query"]) in q["query"]
            else:
                assert q["query"].startswith("Within this video, ")
    for ds in ("qv", "mrhisum"):
        row = next(r for r in selected if r["dataset"] == ds)
        with pytest.raises(ValueError):
            questions(row | {"query_condition": "changed"})
    # Mr.HiSum has one shared concrete template, unaffected by post-hoc labels.
    for r in selected[21:]:
        assert [q["query"] for q in questions(r)] == [q["query"] for q in questions(selected[20])]


def test_qv_annotators_are_not_or_combined():
    result = comparison([1, 0], [0, 1], [[1, 0, 0], [0, 1, 0]], [2, 2])
    assert result["annotator_count"] == 3
    assert result["positive_annotator_count"] == 2
    assert result["annotators"][2]["base_recall_pct"] is None
    assert result["mean"]["base_recall_pct"] == 25
    assert result["mean"]["value_recall_pct"] == 25
    assert result["mean"]["both_hit_seconds"] == 0
    assert result["mean"]["union_selected_seconds"] == 2
    assert result["mean"]["positive_seconds"] == pytest.approx(4 / 3)


def test_no_positive_annotations_retained_without_fake_recall():
    result = comparison([1, 0], [0, 1], [0, 0], [2, 2])
    assert result["positive_annotator_count"] == 0
    assert result["mean"]["value_recall_pct"] is None
    assert result["mean"]["value_only_unlabeled_seconds"] == 1


def test_actual_tail_budget_and_shared_time_partition():
    scores, dt = [0.1, 0.2, 0.9], [5, 5, 2]
    original = copy.deepcopy((scores, dt))
    base = budget_allocation(scores, dt, 0.1)
    value = budget_allocation(scores[::-1], dt, 0.1)
    assert sum(base) == pytest.approx(1.2)
    result = comparison(base, value, [1, 0, 1], dt)["mean"]
    assert result["positive_seconds"] == 7
    assert result["union_selected_seconds"] == pytest.approx(2.4)
    assert result["added_positive_recall_pp"] == pytest.approx(120 / 7)
    assert result["lost_positive_recall_pp"] == pytest.approx(120 / 7)
    assert (scores, dt) == original
    with pytest.raises(ValueError):
        comparison(base, value, [0, 0.5, 1], dt)
    with pytest.raises(ValueError):
        budget_allocation([0.0, np.nan], [2, 2])


def test_budgets_retries_scope_and_source_conditions_are_locked(tmp_path):
    fixed = dict.fromkeys(FIELDS, "fixed")
    old = fixed | {"cases": rows()}
    (tmp_path / "scope.json").write_text(json.dumps(old))
    spec = fixed | {
        "reference_root": str(tmp_path),
        "version": VERSION,
        "cases": select_rows(old["cases"]),
        "execution_authorized": True,
        "formal_new_questions": 160,
        "max_attempts": 160,
        "diagnostic_new_questions": 0,
        "retries": 0,
        "control_model_calls": 0,
        "max_logical_input_tokens": 160 * 24576,
        "max_worker_starts": 2,
        "max_concurrent_gpus": 2,
        "max_worker_seconds": 900,
        "max_gpu_seconds": 1800,
        "max_attempts_per_shard": [80, 80],
        "max_cpu_workers": 4,
        "prompt_spec": {"short": SHORT, "events": EVENTS, "safety": SAFE},
    }
    check_plan(spec)
    for patch in (
        {"retries": 1},
        {"max_attempts": 161},
        {"max_worker_seconds": 901},
        {"model": "other"},
        {"max_frames": 1024},
        {"cases": spec["cases"][::-1]},
        {"control_model_calls": 1},
        {"execution_authorized": False},
    ):
        with pytest.raises(ValueError):
            check_plan(spec | patch)
