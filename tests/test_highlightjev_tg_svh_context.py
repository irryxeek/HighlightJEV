"""Scientific contracts for new global QA weights over frozen temporal predictions."""

import copy
import json

import pytest

from highlightjev.contracts import DIMENSIONS
from highlightjev.tg_fusion_analysis import mean_fusion
from highlightjev.tg_svh_context import (
    DISPLAY,
    OPTIONS,
    RULES,
    VERSION,
    check_plan,
    questions,
    weight_decision,
    weighted_curve,
)


def onehot(index):
    return [float(i == index) for i in range(7)]


def test_only_five_whole_video_choice_questions_without_existing_prediction_inputs():
    row = {
        "key": "svh_soccer_2",
        "dataset": "svhighlights",
        "sport": "soccer",
        "query_condition": "Highlight of this soccer video.",
        "irrelevant_AP": 99.0,
    }
    qa = questions(row)
    assert len(qa) == 5 and len({q["id"] for q in qa}) == 5
    assert all(q["task"] == "choice" and q["options"] == list(OPTIONS) for q in qa)
    assert all(row["query_condition"] in q["query"] for q in qa)
    assert all("99.0" not in q["query"] and "not a timestamp search" in q["query"] for q in qa)
    assert all(RULES[d] in q["query"] for d, q in zip(DIMENSIONS, qa, strict=True))
    assert questions(row | {"irrelevant_AP": 0.0}) == qa
    with pytest.raises(ValueError):
        questions(row | {"query_condition": "Highlight of this baseball video."})


def test_expected_importance_is_not_the_winning_option_probability():
    p = {d: onehot(1) for d in DIMENSIONS}
    p["kinetic"] = [0, 0, 0, 0, 0.25, 0.75, 0]
    result = weight_decision(p)
    assert result["judgments"]["kinetic"]["score"] == 4.75
    assert result["weights"]["kinetic"] == pytest.approx(4.75 / 8.75)
    assert not result["fallback"]


def test_unknown_is_not_silently_treated_as_zero_importance():
    p = {d: onehot(5) for d in DIMENSIONS}
    p["sensory"] = onehot(6)
    result = weight_decision(p)
    assert result["fallback_reason"] == "unknown_dimension"
    assert result["weights"] == dict.fromkeys(DIMENSIONS, 0.2)
    assert result["judgments"]["sensory"]["score"] is None


def test_unknown_tie_and_all_zero_have_predeclared_equal_fallback():
    p = {d: onehot(0) for d in DIMENSIONS}
    assert weight_decision(p)["fallback_reason"] == "all_zero_importance"
    p["affect"] = [0, 0, 0, 0.5, 0, 0, 0.5]
    assert weight_decision(p)["fallback_reason"] == "unknown_dimension"


@pytest.mark.parametrize("bad", ([0.1] * 7, [float("nan")] * 7, [0, 0, 0, 0, 0, 1, -1]))
def test_malformed_model_output_is_a_technical_error_not_a_semantic_fallback(bad):
    p = {d: onehot(2) for d in DIMENSIONS}
    p["outcome"] = bad
    with pytest.raises(ValueError):
        weight_decision(p)


def test_uniform_fallback_preserves_original_arithmetic_and_ties_exactly():
    curves = {d: [0.0123456789 * (i + 1), 0.3, 0.4 / (i + 1)] for i, d in enumerate(DIMENSIONS)}
    assert weighted_curve(curves, dict.fromkeys(DIMENSIONS, 0.2)) == mean_fusion(curves)


def test_weighted_curve_is_per_video_not_per_timestamp_and_does_not_mutate_inputs():
    curves = {d: [i / 10, 1 - i / 10] for i, d in enumerate(DIMENSIONS)}
    original = copy.deepcopy(curves)
    weights = dict.fromkeys(DIMENSIONS, 0.0)
    weights["kinetic"] = 1.0
    assert weighted_curve(curves, weights) == curves["kinetic"]
    assert curves == original
    with pytest.raises(ValueError):
        weighted_curve(curves, weights | {"sensory": 0.2})
    with pytest.raises(ValueError):
        weighted_curve(curves | {"sensory": [0.1]}, weights)


def test_budget_excludes_tg_retries_and_fixed_scope_mutations(tmp_path):
    fixed = {k: k for k in ("model", "model_revision", "model_manifest_sha256", "vendor", "upstream_commit")}
    fixed.update(fps=2, max_frames=512, visual_tokens=16384, context=24576, max_pts_drift_seconds=0.25)
    rows = [{"key": str(i), "shard": i % 4} for i in range(35)]
    (tmp_path / "scope.json").write_text(json.dumps(fixed | {"cases": rows}))
    spec = fixed | {
        "reference_root": str(tmp_path),
        "cases": rows,
        "version": VERSION,
        "execution_authorized": True,
        "formal_new_questions": 175,
        "max_attempts": 175,
        "diagnostic_new_questions": 0,
        "retries": 0,
        "control_model_calls": 0,
        "max_logical_input_tokens": 175 * 24576,
        "max_worker_starts": 4,
        "max_concurrent_gpus": 4,
        "max_worker_seconds": 900,
        "max_gpu_seconds": 3600,
        "max_cpu_workers": 8,
        "max_attempts_per_shard": [45, 45, 45, 40],
        "prompt_spec": {"options": list(OPTIONS), "definitions": RULES, "display": DISPLAY},
    }
    check_plan(spec)
    for patch in (
        {"control_model_calls": 1},
        {"retries": 1},
        {"max_attempts": 180},
        {"max_frames": 1024},
        {"cases": rows[::-1]},
        {"execution_authorized": False},
    ):
        with pytest.raises(ValueError):
            check_plan(spec | patch)
