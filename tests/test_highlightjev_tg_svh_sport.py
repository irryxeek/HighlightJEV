"""Reused controls never enter the new model; the official cache path stays paired."""

import copy
import json

import pytest

from highlightjev.tg_svh_sport import VERSION, cache_audit, check_plan, expected_tokens, questions


def test_new_questions_exclude_the_already_completed_single_query():
    row = {
        "key": "svh_ice_hockey_38",
        "dataset": "svhighlights",
        "sport": "ice_hockey",
        "query_condition": "Highlight of this ice_hockey video.",
    }
    qs = questions(row)
    assert len(qs) == 5
    assert all(":TG5:" in q["id"] and q["task"] == "grounding" for q in qs)
    assert all(row["query_condition"] in q["query"] for q in qs)
    assert not any("original_query" in q["id"] for q in qs)


def test_cache_warmup_is_counted_separately_from_five_formal_queries():
    contracts = [{"input_tokens": n} for n in (101, 102, 103, 104, 105)]
    assert expected_tokens(contracts) == 3 * 515 + 101


def test_all_formal_calls_require_cache_hits_and_complete_repeat_vectors():
    a = [[0.1, 0.6] for _ in range(5)]
    fresh = [[0.2, 0.7] for _ in range(5)]
    stats = {"queries": 11, "misses": 1, "hits": 10}
    audit = cache_audit(a, a, fresh, stats)
    assert audit["cached_gate_passed"]
    assert audit["fresh_max_abs_error"] == pytest.approx(0.1)
    assert not audit["cross_path_equivalence_claimed"]
    assert not cache_audit(a, a, fresh, stats | {"misses": 2, "hits": 9})["cached_gate_passed"]
    bad = copy.deepcopy(a)
    bad[-1][-1] += 0.01
    assert not cache_audit(a, bad, fresh, stats)["cached_gate_passed"]
    with pytest.raises(ValueError, match="complete five-value"):
        cache_audit(a[:-1], a, fresh, stats)


@pytest.fixture
def spec(tmp_path):
    fixed = {k: k for k in ("model", "model_revision", "model_manifest_sha256", "vendor", "upstream_commit")}
    fixed.update(fps=2.0, max_frames=512, visual_tokens=16384, context=24576, max_pts_drift_seconds=0.25)
    rows = [{"key": str(i), "shard": i % 4} for i in range(35)]
    (tmp_path / "scope.json").write_text(json.dumps(fixed | {"cases": rows}))
    return fixed | {
        "cases": rows,
        "reference_root": str(tmp_path),
        "version": VERSION,
        "execution_authorized": True,
        "retries": 0,
        "max_attempts": 560,
        "formal_new_questions": 175,
        "max_attempts_per_shard": [144, 144, 144, 128],
        "max_worker_starts": 4,
        "max_concurrent_gpus": 4,
        "max_worker_seconds": 1800,
        "max_gpu_seconds": 7200,
        "max_logical_input_tokens": 560 * 24576,
    }


def test_fixed_scope_and_budget_cannot_silently_change(spec):
    check_plan(spec)
    for patch in (
        {"max_attempts": 630},
        {"fps": 4.0},
        {"execution_authorized": False},
        {"retries": 1},
        {"max_gpu_seconds": 14400},
    ):
        with pytest.raises(ValueError):
            check_plan(spec | patch)
    with pytest.raises(ValueError, match="identities"):
        check_plan(spec | {"cases": list(reversed(spec["cases"]))})
