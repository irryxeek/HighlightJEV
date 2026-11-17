"""CPU contracts for relative event ranking, abstention, and local-score preservation."""

import copy

import pytest

from highlightjev.event_rank import (
    OPTIONS,
    apply_comparisons,
    candidate_plan,
    export_order,
    pair_decision,
    stable_order,
)


def fixture():
    intervals = [{"id": f"w{i}", "start": i * 3.0, "end": (i + 1) * 3.0, "parents": []} for i in range(6)]
    l1 = [{"interval": t} for t in intervals]
    events = [
        {"interval": {"id": "e01", "start": 0.0, "end": 6.0, "parents": ["w0", "w1"]}},
        {"interval": intervals[2]},
        {"interval": {"id": "e34", "start": 9.0, "end": 15.0, "parents": ["w3", "w4"]}},
    ]
    old = {"events": events, "selected_ids": ["w0", "w1", "w2", "w3", "w4"]}
    row = {
        "dataset": "qv",
        "key": "qv_test",
        "query": "A hand points to a trail sign.",
        "query_condition": "A hand points to a trail sign.",
    }
    scores = dict(zip([t["id"] for t in intervals], [1.0, 3.0, None, 4.0, 2.0, 0.0], strict=True))
    return row, l1, old, scores


def one_hot(i):
    return [float(j == i) for j in range(5)]


def test_exact_candidate_coverage_and_unknown_lock():
    row, l1, old, scores = fixture()
    plan = candidate_plan(row, l1, old, scores)
    assert len(plan["candidates"]) == 3 and plan["formal_questions"] == 2
    assert plan["baseline_order"] == ["e34", "e01"]
    assert plan["candidates"][1]["locked_all_unknown"]


def test_both_directions_keep_original_query_without_old_scores():
    row, l1, old, scores = fixture()
    plan = candidate_plan(row, l1, old, scores)
    ab, ba = plan["questions"]
    assert all(q["task"] == "choice" and q["options"] == list(OPTIONS) for q in (ab, ba))
    assert all(row["query"] in q["query"] and "old_score" not in q["query"] for q in (ab, ba))
    assert "A=[0.000, 6.000)" in ab["query"] and "A=[9.000, 15.000)" in ba["query"]
    assert ab["id"] != ba["id"]


def test_mr_has_no_fabricated_query_requirement():
    row, l1, old, scores = fixture()
    row = {"dataset": "mrhisum", "key": "mr_test", "query_condition": "Highlight of this video."}
    q = candidate_plan(row, l1, old, scores)["questions"][0]
    assert "without an external content query" in q["query"]
    assert "User request:" not in q["query"]


@pytest.mark.parametrize(
    "a,b,state",
    [
        (0, 1, "consistent_preference"),
        (1, 0, "consistent_preference"),
        (2, 2, "tie"),
        (3, 3, "incomparable"),
        (4, 4, "unknown"),
        (0, 0, "direction_disagreement"),
        (1, 1, "direction_disagreement"),
        (0, 4, "direction_disagreement"),
    ],
)
def test_direction_consistency_and_abstention(a, b, state):
    pair = {"id": "p", "a": "a", "b": "b", "ab": "ab", "ba": "ba"}
    d = pair_decision(pair, {"ab": one_hot(a), "ba": one_hot(b)})
    assert d["state"] == state
    assert (d["edge"] is not None) == (state == "consistent_preference")


def test_probability_tie_does_not_force_a_winner():
    pair = {"id": "p", "a": "a", "b": "b", "ab": "ab", "ba": "ba"}
    assert pair_decision(pair, {"ab": [0.5, 0.5, 0, 0, 0], "ba": one_hot(0)})["edge"] is None


def test_no_preference_is_exact_identity():
    row, l1, old, scores = fixture()
    plan = candidate_plan(row, l1, old, scores)
    result = apply_comparisons(plan, {q["id"]: one_hot(2) for q in plan["questions"]}, l1, 18.0, 2.0)
    assert result["graph"]["order"] == plan["baseline_order"]
    assert all(x["old_score"] == x["export_score"] for x in result["prediction"]["local"])
    assert result["prediction"]["dense"] == export_order(plan, plan["baseline_order"], l1, 18.0, 2.0)["dense"]


def test_reorder_preserves_local_differences_unknown_and_non_candidates():
    row, l1, old, scores = fixture()
    original = copy.deepcopy((l1, old, scores))
    plan = candidate_plan(row, l1, old, scores)
    result = export_order(plan, ["e01", "e34"], l1, 18.0, 1.0)
    values = [v["export_score"] for v in result["local"]]
    assert values == [2.0, 4.0, None, 3.0, 1.0, 0.0]
    assert values[1] - values[0] == scores["w1"] - scores["w0"]
    assert values[4] - values[3] == scores["w4"] - scores["w3"]
    assert result["dense"][6]["score"] == -1.0 and result["dense"][6]["unknown_fraction"] == 1.0
    assert (l1, old, scores) == original


def test_cycle_is_reported_and_preserves_old_order_inside_component():
    old = ["b", "a", "c", "d"]
    graph = stable_order(old, [["a", "b"], ["b", "c"], ["c", "a"], ["d", "a"]])
    assert graph["order"] == ["d", "b", "a", "c"]
    assert graph["cycles"] == [["b", "a", "c"]]
    assert len(graph["ignored_cycle_edges"]) == 3


def test_unconstrained_order_is_stable_and_strict_edges_are_respected():
    assert stable_order(["a", "b", "c"], [])["order"] == ["a", "b", "c"]
    assert stable_order(["a", "b", "c"], [["c", "a"]])["order"] == ["b", "c", "a"]


def test_incomplete_responses_are_not_silently_backfilled():
    row, l1, old, scores = fixture()
    plan = candidate_plan(row, l1, old, scores)
    with pytest.raises(ValueError, match="every frozen"):
        apply_comparisons(plan, {}, l1, 18.0, 2.0)


def test_gapped_or_overlapping_events_rejected():
    row, l1, old, scores = fixture()
    old["events"][0]["interval"]["parents"] = ["w0", "w3"]
    with pytest.raises(ValueError, match="contiguous"):
        candidate_plan(row, l1, old, scores)
    row, l1, old, scores = fixture()
    old["events"].append(old["events"][0])
    with pytest.raises(ValueError, match="overlap"):
        candidate_plan(row, l1, old, scores)


def test_equal_anchors_do_not_create_an_artificial_score_margin():
    row, l1, old, scores = fixture()
    scores["w3"], scores["w4"] = 1.0, 3.0
    plan = candidate_plan(row, l1, old, scores)
    result = export_order(plan, list(reversed(plan["baseline_order"])), l1, 18.0, 2.0)
    assert all(v == 0 for v in result["event_offsets"].values())


def test_duplicate_or_removed_event_order_is_rejected():
    row, l1, old, scores = fixture()
    plan = candidate_plan(row, l1, old, scores)
    with pytest.raises(ValueError, match="rankable"):
        export_order(plan, ["e01", "e01"], l1, 18.0, 2.0)
