"""Fixed selection, exact duration budgets, and no hidden extra query contracts."""

import copy
import json

import numpy as np
import pytest

from highlightjev.svh_complementarity import budget_allocation, overlap_stats
from highlightjev.tg_svh_query28 import (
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
            "key": f"svh_{s}_{i}",
            "vid": f"{s}_{i}",
            "sport": s,
            "dataset": "svhighlights",
            "query_condition": f"Highlight of this {s} video.",
            "shard": i % 4,
            "duration": 100 + i,
        }
        for s in EVENTS
        for i in range(5)
    ]


def test_selection_is_per_sport_permutation_invariant_and_ignores_metrics():
    original = rows()
    selected = select_rows(original)
    assert len(selected) == 7
    assert {r["sport"] for r in selected} == set(EVENTS)
    assert [r["key"] for r in select_rows(original[::-1])] == [r["key"] for r in selected]
    modified = [r | {"GT_AP": 100 if i % 2 else 0} for i, r in enumerate(original)]
    assert [r["key"] for r in select_rows(modified)] == [r["key"] for r in selected]
    assert [sum(r["shard"] == i for r in selected) for i in range(2)] == [4, 3]


def test_exactly28_new_grounding_questions_no_old_query_reexecution():
    all_q = [q for row in select_rows(rows()) for q in questions(row)]
    assert len(all_q) == len({q["id"] for q in all_q}) == 28
    for row in select_rows(rows()):
        for arm, q in zip(NEW_ARMS, questions(row), strict=True):
            assert q["task"] == "grounding" and "options" not in q
            assert q["id"].endswith(arm) and row["query_condition"] in q["query"]
            assert q["query"] != row["query_condition"]
            assert SAFE in q["query"]
    with pytest.raises(ValueError):
        questions(select_rows(rows())[0] | {"query_condition": "changed"})


def test_partial_tail_and_fractional_cutoff_use_actual_seconds():
    result = budget_allocation([0.1, 0.2, 0.9], [2, 2, 1], 0.5)
    assert result.tolist() == pytest.approx([0, 1.5, 1])
    assert sum(result) == pytest.approx(2.5)


def test_ties_are_chronological_without_gt_or_mutation():
    scores, dt = [0.5] * 5, [2] * 5
    frozen = copy.deepcopy((scores, dt))
    assert budget_allocation(scores, dt, 0.3).tolist() == [2, 1, 0, 0, 0]
    assert (scores, dt) == frozen


def test_complementarity_partitions_all_positive_time_and_counts_union_budget():
    stats = overlap_stats([2, 0, 0, 0], [0, 1, 1, 0], [1, 1, 0, 1], [2, 2, 2, 2])
    assert stats["base_only_hit_seconds"] == 2
    assert stats["value_only_hit_seconds"] == 1
    assert stats["value_only_unlabeled_seconds"] == 1
    assert stats["neither_hit_seconds"] == 3
    assert stats["union_selected_seconds"] == 4
    assert stats["recall_change_pp"] == pytest.approx(-100 / 6)
    assert (
        sum(
            stats[k]
            for k in (
                "both_hit_seconds",
                "base_only_hit_seconds",
                "value_only_hit_seconds",
                "neither_hit_seconds",
            )
        )
        == 6
    )


def test_fractional_shared_cell_intersection_is_minimum_allocation():
    stats = overlap_stats([1.2, 0.8], [0.8, 1.2], [1, 0], [2, 2])
    assert stats["both_hit_seconds"] == pytest.approx(0.8)
    assert stats["union_selected_seconds"] == pytest.approx(2.4)


@pytest.mark.parametrize("scores,dt", [([np.nan], [2]), ([0.1], [0]), ([0.2], [1, 1])])
def test_invalid_scores_or_time_cannot_silently_enter_diagnosis(scores, dt):
    with pytest.raises(ValueError):
        budget_allocation(scores, dt)


def test_no_retries_expansion_or_model_input_change(tmp_path):
    fixed = dict.fromkeys(FIELDS, "fixed")
    old = fixed | {"cases": rows()}
    (tmp_path / "scope.json").write_text(json.dumps(old))
    spec = fixed | {
        "reference_root": str(tmp_path),
        "version": VERSION,
        "cases": select_rows(old["cases"]),
        "execution_authorized": True,
        "formal_new_questions": 28,
        "max_attempts": 28,
        "diagnostic_new_questions": 0,
        "retries": 0,
        "control_model_calls": 0,
        "max_logical_input_tokens": 28 * 24576,
        "max_worker_starts": 2,
        "max_concurrent_gpus": 2,
        "max_worker_seconds": 600,
        "max_gpu_seconds": 1200,
        "max_attempts_per_shard": [16, 12],
        "max_cpu_workers": 4,
        "prompt_spec": {"short": SHORT, "events": EVENTS, "safety": SAFE},
    }
    check_plan(spec)
    for patch in (
        {"retries": 1},
        {"max_attempts": 29},
        {"model": "other"},
        {"max_frames": 1024},
        {"cases": spec["cases"][::-1]},
        {"control_model_calls": 1},
        {"execution_authorized": False},
    ):
        with pytest.raises(ValueError):
            check_plan(spec | patch)
