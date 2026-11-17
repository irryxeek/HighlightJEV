"""Local-QA pilot: selection, complete target coverage, and uncertainty/export contracts."""

import copy
import json

import pytest

from highlightjev.contracts import DIMENSIONS
from highlightjev.qa_svh_pilot import VERSION, aggregate_cell, check_plan, questions, select_rows
from highlightjev.tg_svhighlights import project_svh


def hot(index):
    return [float(i == index) for i in range(7)]


def rows35():
    return [
        {
            "key": f"sport{i // 5}_{i}",
            "sport": f"sport{i // 5}",
            "shard": i % 4,
            "query_condition": f"Highlight of this sport{i // 5} video.",
        }
        for i in range(35)
    ]


def test_selection_ignores_order_labels_and_scores_and_has_distinct_sports():
    rows = rows35()
    first = select_rows(rows)
    assert first == select_rows(rows[::-1])
    assert len(first) == 3 and len({r["sport"] for r in first}) == 3
    changed = [r | {"unread_metric": 99 - i} for i, r in enumerate(rows)]
    assert [r["key"] for r in first] == [r["key"] for r in select_rows(changed)]
    assert [r["shard"] for r in first] == [0, 1, 2]
    assert len({r["key"] for r in first}) == 3


def test_complete_grid_not_only_previously_high_scoring_candidates():
    row = rows35()[0]
    record = {"grid_thw": [256, 8, 8], "score_bounds": [[2.25 * i, 2.25 * (i + 1)] for i in range(256)]}
    result = questions(row, record)
    assert len(result) == 1280 and len({x["question"]["id"] for x in result}) == 1280
    assert [x["cell_index"] for x in result] == [i for i in range(256) for _ in range(5)]
    assert all(x["question"]["task"] == "choice" and len(x["question"]["options"]) == 7 for x in result)
    assert "[0.000, 2.250)" in result[0]["question"]["query"]
    assert "[573.750, 576.000)" in result[-1]["question"]["query"]
    with pytest.raises(ValueError):
        questions(row, record | {"score_bounds": record["score_bounds"][:20]})


def test_all_unknown_is_null_and_exports_below_known_zero():
    w = dict.fromkeys(DIMENSIONS, 0.2)
    u = aggregate_cell({d: hot(6) for d in DIMENSIONS}, w)
    z = aggregate_cell({d: hot(0) for d in DIMENSIONS}, w)
    assert all(v is None for v in u["scores_0_to_5"].values())
    assert all(v == 0 for v in u["export_scores"].values())
    assert all(v == pytest.approx(1 / 6) for v in z["export_scores"].values())


def test_partial_unknown_renormalizes_only_known_weight_mass():
    p = {d: hot(6) for d in DIMENSIONS}
    p["outcome"], p["kinetic"] = hot(5), hot(0)
    w = {"outcome": 0.1, "information": 0.1, "affect": 0.2, "kinetic": 0.3, "sensory": 0.3}
    before = copy.deepcopy((p, w))
    result = aggregate_cell(p, w)
    assert result["scores_0_to_5"] == {"QA5_max": 5, "QA5_mean": 2.5, "QA5_context_weighted": 1.25}
    assert result["known_weight_mass"] == pytest.approx(0.4)
    assert (p, w) == before


def test_bad_probabilities_and_weights_are_errors_not_unknown_fallbacks():
    p = {d: hot(4) for d in DIMENSIONS}
    with pytest.raises(ValueError):
        aggregate_cell(p | {"affect": [0.1] * 7}, dict.fromkeys(DIMENSIONS, 0.2))
    with pytest.raises(ValueError):
        aggregate_cell(p, dict.fromkeys(DIMENSIONS, 0.3))


def test_ordinal_affine_export_uses_the_unchanged_overlap_grid():
    result = project_svh([1 / 6, 1.0], [[0, 3], [3, 6]], 6, 3)
    assert [c["score"] for c in result] == pytest.approx([1 / 6, 7 / 12, 1])


def test_scope_does_not_expand_to_all35_or_repeat_tg(tmp_path):
    old = {k: k for k in ("model", "model_revision", "model_manifest_sha256", "vendor", "upstream_commit")}
    old.update(
        fps=2, max_frames=512, visual_tokens=16384, context=24576, max_pts_drift_seconds=0.25, cases=rows35()
    )
    (tmp_path / "scope.json").write_text(json.dumps(old))
    spec = old | {
        "reference_root": str(tmp_path),
        "version": VERSION,
        "cases": select_rows(old["cases"]),
        "execution_authorized": True,
        "formal_new_questions": 3840,
        "max_attempts": 3840,
        "retries": 0,
        "max_logical_input_tokens": 3840 * 24576,
        "max_worker_starts": 3,
        "max_concurrent_gpus": 3,
        "max_worker_seconds": 900,
        "max_gpu_seconds": 2700,
        "max_attempts_per_shard": [1280] * 3,
        "max_cpu_workers": 3,
        "new_TG_calls": 0,
        "new_global_weight_calls": 0,
    }
    check_plan(spec)
    for patch in (
        {"cases": old["cases"]},
        {"max_attempts": 4000},
        {"retries": 1},
        {"new_TG_calls": 1},
        {"max_frames": 1024},
    ):
        with pytest.raises(ValueError):
            check_plan(spec | patch)
