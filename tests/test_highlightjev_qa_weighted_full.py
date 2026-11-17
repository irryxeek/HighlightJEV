"""No-model contracts for full-scope reuse, unknowns, and exact equal fallback."""

import copy
import json

import pytest

from highlightjev.contracts import DIMENSIONS, grade
from highlightjev.qa_weighted_full import select_rows, window_scores
from highlightjev.tg_qv_mr_context import questions
from highlightjev.tg_svh_context import weight_decision


def sample_rows():
    return [
        {
            "key": f"{ds}_{i}",
            "dataset": ds,
            "source_video": str(i // 4),
            "query": str(i),
            "query_condition": str(i) if ds == "qv" else "Highlight of this video.",
        }
        for ds, n in (("qv", 1550), ("mrhisum", 1888))
        for i in range(n)
    ]


def distribution(value):
    return [float(i == value) for i in range(7)]


def window(values):
    dims = {d: grade(distribution(v)) for d, v in zip(DIMENSIONS, values, strict=True)}
    known = [j["score"] for j in dims.values() if j["score"] is not None]
    return {"dimensions": dims, "score": max(known) if known else None, "status": "complete"}


def test_full_scope_reuses_forty_and_never_sends_them_to_workers():
    rows = sample_rows()
    reused = {f"{ds}_{i}" for ds in ("qv", "mrhisum") for i in range(20)}
    selected = select_rows(rows, reused)
    assert [r["key"] for r in selected] == [r["key"] for r in rows]
    assert sum(r["new_attempts"] for r in selected) == 16990
    assert [sum(r["new_attempts"] for r in selected if r["shard"] == i) for i in range(4)] == [
        4250,
        4250,
        4245,
        4245,
    ]
    assert all(r["shard"] is None and r["new_attempts"] == 0 for r in selected if r["reuse_weight"])
    for invalid in (rows[:-1], rows[:-1] + rows[:1]):
        with pytest.raises(ValueError):
            select_rows(invalid, reused)
    with pytest.raises(ValueError):
        select_rows(rows, set(list(reused)[:-1]))


def test_local_unknown_is_not_zero_and_known_mass_is_renormalized():
    w = window([5, 0, 6, 6, 6])
    decision = {"weights": dict(zip(DIMENSIONS, [0.1, 0.3, 0.2, 0.2, 0.2], strict=True)), "fallback": False}
    assert window_scores(w, decision) == {"QA5_max": 5, "QA5_mean": 2.5, "QA5_context_weighted": 1.25}
    assert all(x is None for x in window_scores(window([6] * 5), decision).values())
    zero_mass = {"weights": dict(zip(DIMENSIONS, [0, 0, 0, 0, 1], strict=True)), "fallback": False}
    assert window_scores(w, zero_mass)["QA5_context_weighted"] is None


def test_global_unknown_or_zero_falls_back_to_exact_original_mean():
    for values in ([1, 2, 6, 4, 5], [0, 0, 0, 0, 0]):
        decision = weight_decision({d: distribution(v) for d, v in zip(DIMENSIONS, values, strict=True)})
        assert decision["fallback"]
        scores = window_scores(window([1, 2, 3, 4, 6]), decision)
        assert scores["QA5_context_weighted"] == scores["QA5_mean"] == 2.5


def test_saved_probabilities_and_numeric_scores_cannot_disagree():
    w = window([1, 2, 3, 4, 5])
    altered = copy.deepcopy(w)
    altered["dimensions"]["outcome"]["score"] = 5
    with pytest.raises(ValueError):
        window_scores(altered, {"weights": dict.fromkeys(DIMENSIONS, 0.2), "fallback": True})


def test_weights_preserve_each_query_and_ignore_ground_truth():
    a, b = sample_rows()[:2]
    assert a["source_video"] == b["source_video"]
    assert questions(a) != questions(b)
    assert questions(a) == questions(a | {"AP": 100, "GT": "different"})


def test_full_run_bounds_fail_closed_and_do_not_inherit_old_attempts(tmp_path, monkeypatch):
    import highlightjev.qa_weighted_full as module

    rows = sample_rows()
    reused = {f"{ds}_{i}" for ds in ("qv", "mrhisum") for i in range(20)}
    ref, old = tmp_path / "reference", tmp_path / "old"
    ref.mkdir()
    old.mkdir()
    fields = dict.fromkeys(module.FIELDS, "unchanged")
    (ref / "scope.json").write_text(json.dumps({"cases": rows}))
    (old / "scope.json").write_text(json.dumps(fields | {"cases": [r for r in rows if r["key"] in reused]}))
    monkeypatch.setattr(module, "REFERENCE", ref)
    monkeypatch.setattr(module, "WEIGHT_REFERENCE", old)
    spec = fields | {
        "version": module.VERSION,
        "cases": select_rows(rows, reused),
        "execution_authorized": True,
        "total_cases": 3438,
        "reused_cases": 40,
        "formal_new_questions": 16990,
        "max_attempts": 16990,
        "max_logical_input_tokens": 417546240,
        "retries": 0,
        "diagnostic_new_questions": 0,
        "new_local_QA_calls": 0,
        "new_TG_calls": 0,
        "max_worker_starts": 4,
        "max_concurrent_gpus": 4,
        "max_worker_seconds": 10800,
        "max_gpu_seconds": 43200,
        "max_attempts_per_shard": [4250, 4250, 4245, 4245],
    }
    module.check_plan(spec)
    for update in (
        {"max_attempts": 16991},
        {"retries": 1},
        {"new_local_QA_calls": 1},
        {"new_TG_calls": 1},
        {"model": "different"},
        {"execution_authorized": False},
        {"max_worker_starts": 5},
        {"cases": spec["cases"][::-1]},
    ):
        with pytest.raises(ValueError):
            module.check_plan(spec | update)
