"""No model calls: full extension keeps the pilot event and export contracts."""

import copy
import itertools

import pytest

from highlightjev.contracts import Interval, ScoredInterval
from highlightjev.event_rank_full_core import assemble_events, merge_plan, reachable_audit
from highlightjev.l2_pilot import CONFIG
from highlightjev.pipeline import run_l2


def inputs():
    return [
        ScoredInterval(
            Interval(f"w{i}", i * 3.0, (i + 1) * 3.0),
            {
                d: {"score": (i + j) % 6}
                for j, d in enumerate(("outcome", "information", "affect", "kinetic", "sensory"))
            },
        )
        for i in range(8)
    ]


def test_structural_merger_matches_original_all_reachable_branches():
    items = inputs()
    plan = merge_plan({"dataset": "mrhisum", "key": "test"}, items)
    for bits in itertools.product((False, True), repeat=len(plan["questions"])):
        answers = {
            q["question"]["id"]: [1.0, 0.0, 0.0] if b else [0.0, 1.0, 0.0]
            for q, b in zip(plan["questions"], bits, strict=True)
        }
        new = assemble_events(plan, answers)
        it = iter(bits)

        def ask(q, it=it):
            if ":merge:" in q["id"]:
                return [1.0, 0.0, 0.0] if next(it) else [0.0, 1.0, 0.0]
            return [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]

        old, decisions, chosen = run_l2(ask, items, CONFIG)
        assert chosen == new["selected_ids"]
        assert decisions == new["merge_decisions"]
        assert sorted(
            (e.interval.id, e.interval.start, e.interval.end, list(e.interval.parents)) for e in old
        ) == sorted(
            (e["interval"]["id"], e["interval"]["start"], e["interval"]["end"], e["interval"]["parents"])
            for e in new["events"]
        )


def test_merge_tie_unknown_and_missing():
    plan = merge_plan({"dataset": "mrhisum", "key": "test"}, inputs())
    for value in ([0.0, 0.0, 1.0], [0.5, 0.5, 0.0]):
        new = assemble_events(plan, {q["question"]["id"]: value for q in plan["questions"]})
        assert len(new["events"]) == len(plan["selected_ids"])
    with pytest.raises(ValueError):
        assemble_events(plan, {})


def test_reachable_budget_and_all_unknown():
    plan = merge_plan({"dataset": "mrhisum", "key": "test"}, inputs())
    scores = {i: 2.0 for i in plan["selected_ids"]}
    audit = reachable_audit(plan, scores)
    n = len(scores)
    assert audit["max_comparison_calls"] == n * (n - 1)
    assert audit["unknown_floor_safe"]
    unknown = reachable_audit(plan, dict.fromkeys(scores))
    assert unknown["max_comparison_calls"] == 0
    assert unknown["min_possible_known_export"] is None


def test_qv_request_preserved_without_changing_merge_options():
    mr = merge_plan({"dataset": "mrhisum", "key": "same"}, inputs())
    qv = merge_plan({"dataset": "qv", "key": "same", "query": "A dog runs."}, inputs())
    assert mr["selected_ids"] == qv["selected_ids"]
    for a, b in zip(mr["questions"], qv["questions"], strict=True):
        assert a["question"]["options"] == b["question"]["options"]
        assert b["question"]["query"].startswith(a["question"]["query"])
        assert "A dog runs." in b["question"]["query"]


def test_unsafe_export_envelope_detected():
    plan = {
        "selected_ids": ["a", "b", "c"],
        "intervals": [
            {"id": i, "start": 3.0 * n, "end": 3.0 * (n + 1), "parents": []}
            for n, i in enumerate(["a", "b", "c"])
        ],
        "questions": [{"a": "a", "b": "b", "question": {"id": "merge"}}],
    }
    original = copy.deepcopy(plan)
    audit = reachable_audit(plan, {"a": 0.0, "b": 5.0, "c": 0.0})
    assert audit["min_possible_known_export"] == -2.5 and not audit["unknown_floor_safe"]
    assert plan == original


def test_actual_export_guard_retains_whole_original_curve_and_proposal():
    from highlightjev.event_rank import candidate_plan, export_order
    from highlightjev.event_rank_full_core import guarded_result

    l1 = [
        {"interval": {"id": f"w{i}", "start": 3.0 * i, "end": 3.0 * (i + 1), "parents": []}} for i in range(3)
    ]
    events = {
        "events": [
            {"interval": {"id": "merged", "start": 0.0, "end": 6.0, "parents": ["w0", "w1"]}},
            {"interval": l1[2]["interval"]},
        ],
        "selected_ids": ["w0", "w1", "w2"],
    }
    row = {
        "key": "test",
        "dataset": "mrhisum",
        "duration": 9.0,
        "annotation_duration": 9.0,
        "grid_seconds": 1.0,
    }
    plan = candidate_plan(row, l1, events, {"w0": 0.0, "w1": 5.0, "w2": 0.0})
    pair = plan["pairs"][0]
    result = guarded_result(
        plan, {pair["ab"]: [0.0, 1.0, 0.0, 0.0, 0.0], pair["ba"]: [1.0, 0.0, 0.0, 0.0, 0.0]}, l1, row
    )
    assert result["export_guard"]["triggered"]
    assert result["prediction"] == export_order(plan, plan["baseline_order"], l1, 9.0, 1.0)
    assert result["proposed_prediction"]["local"][0]["export_score"] == -2.5
    safe = guarded_result(
        plan, {pair["ab"]: [1.0, 0.0, 0.0, 0.0, 0.0], pair["ba"]: [0.0, 1.0, 0.0, 0.0, 0.0]}, l1, row
    )
    assert not safe["export_guard"]["triggered"] and "proposed_prediction" not in safe
