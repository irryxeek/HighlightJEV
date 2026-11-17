"""Synthetic CPU regression contracts for full-event first scoring."""

import copy
import inspect
import itertools
import json

import pytest

from highlightjev.contracts import DIMENSIONS, Interval
from highlightjev.event_rank import pair_decision, stable_order
from highlightjev.full_event_core import (
    PRIMARY,
    VERSION,
    assemble_partition,
    build_score_plan,
    export_scores,
    initial_plan,
    mergesort_bound,
    rank_events,
)
from highlightjev.prompts import score_question


def row(duration=15.5, dataset="qv"):
    return {
        "key": dataset + "_synthetic",
        "dataset": dataset,
        "duration": duration,
        "query": "A person points toward the trail sign.",
        "query_condition": "A person points toward the trail sign.",
    }


def one_hot(index, count=5):
    return [float(i == index) for i in range(count)]


def partition(r, choice=2):
    plan = initial_plan(r)
    answers = {q["question"]["id"]: one_hot(choice, 3) for q in plan["questions"]}
    return assemble_partition(plan, answers)


def scoring(r, choice=4):
    p = partition(r)
    ranking = rank_events(r, p["events"], lambda q: one_hot(choice))
    return p, ranking, build_score_plan(r, p, ranking)


def context(entry):
    return json.loads(entry["question"]["query"].split("Event context: ")[1])


def synthetic_decision(a, b, ab, ba):
    pair = {"id": f"pair:{a}:{b}", "a": a, "b": b, "ab": f"{a}:{b}:ab", "ba": f"{a}:{b}:ba"}
    return pair_decision(pair, {pair["ab"]: ab, pair["ba"]: ba})


def synthetic_ranking(events, decisions):
    ids = [e["interval"]["id"] for e in events]
    return {
        "decisions": decisions,
        "graph": stable_order(ids, [d["edge"] for d in decisions if d["edge"]]),
    }


def weights():
    return {"weights": dict.fromkeys(DIMENSIONS, 0.2), "fallback": False}


def test_scope_duration_full_grid_short_tail_and_single_window():
    r = row()
    r["sampled_duration"] = 15.1
    plan = initial_plan(r)
    assert [t["id"] for t in plan["windows"]] == [f"w{i:05d}" for i in range(6)]
    assert plan["windows"][-1] == {"id": "w00005", "start": 15.0, "end": 15.5, "parents": []}
    assert plan["merge_calls"] == 5 and plan["score_calls"] == 30
    assert len(plan["questions"]) == len(plan["windows"]) - 1
    assert all(r["query"] not in e["question"]["query"] for e in plan["questions"])
    assert all("query-independent" in e["question"]["query"] for e in plan["questions"])
    p = partition(row(0.5))
    ranking = rank_events(row(0.5), p["events"], lambda q: pytest.fail("No singleton comparison"))
    assert p["coverage"]["end"] == 0.5 and ranking["formal_questions"] == 0
    assert build_score_plan(row(0.5), p, ranking)["formal_questions"] == 5


def test_unknown_boundaries_and_preferences_retain_every_window():
    p, ranking, plan = scoring(row())
    assert len(p["events"]) == 6
    assert p["coverage"]["each_window_exactly_once"]
    assert all(d["state"] == "unknown" and not d["merge"] for d in p["decisions"])
    assert all(d["state"] == "unknown" and d["edge"] is None for d in ranking["decisions"])
    assert ranking["algorithm_order"] == [e["interval"]["id"] for e in p["events"]]
    assert plan["formal_questions"] == 30
    assert all(len(e["question"]["options"]) == 7 for e in plan["entries"])


def test_twelve_second_cap_splits_a_continuous_chain_without_dropping_windows():
    p = partition(row(27.5), choice=0)
    assert [(e["interval"]["start"], e["interval"]["end"]) for e in p["events"]] == [
        (0, 12),
        (12, 24),
        (24, 27.5),
    ]
    assert [len(e["parent_ids"]) for e in p["events"]] == [4, 4, 2]
    forced = [d for d in p["decisions"] if d["forced_max_duration_boundary"]]
    assert len(forced) == 2 and all(d["model_merge"] and not d["merge"] for d in forced)
    assert sum(e["interval"]["end"] - e["interval"]["start"] for e in p["events"]) == 27.5


def test_ambiguous_boundary_and_bad_boundary_answers():
    plan = initial_plan(row(6))
    qid = plan["questions"][0]["question"]["id"]
    p = assemble_partition(plan, {qid: [0.5, 0.5, 0]})
    assert len(p["events"]) == 2 and p["decisions"][0]["state"] == "probability_tie"
    for bad in ({}, {qid: [1, 0, 0], "extra": [1, 0, 0]}):
        with pytest.raises(ValueError, match="Exactly one"):
            assemble_partition(plan, bad)
    with pytest.raises(ValueError, match="Invalid option probabilities"):
        assemble_partition(plan, {qid: one_hot(0, 5)})
    altered = copy.deepcopy(plan)
    altered["questions"] = []
    with pytest.raises(ValueError, match="every adjacent"):
        assemble_partition(altered, {})


def test_mergesort_budget_and_replay_are_deterministic_for_every_six_event_order():
    r = row(18)
    p = partition(r)
    ids = [e["interval"]["id"] for e in p["events"]]
    maximum = 0
    for order in itertools.permutations(ids):
        positions = {eid: i for i, eid in enumerate(order)}

        def ask(q, positions=positions):
            a, b, direction = q["id"].split(":")[-3:]
            a_wins = positions[a] < positions[b]
            return one_hot(0 if a_wins == (direction == "ab") else 1)

        ranking = rank_events(r, p["events"], ask)
        assert ranking["algorithm_order"] == list(order)
        assert ranking["formal_questions"] <= 22
        assert len({frozenset((d["a"], d["b"])) for d in ranking["decisions"]}) * 2 == len(
            ranking["questions"]
        )
        maximum = max(maximum, ranking["formal_questions"])
    assert maximum == 22 == 2 * mergesort_bound(6)
    replayed = rank_events(r, p["events"], lambda q: ranking["responses"][q["id"]])
    assert replayed == ranking
    assert mergesort_bound(0) == mergesort_bound(1) == 0
    assert mergesort_bound(50) == 237 and mergesort_bound(94) == 531
    for invalid in (-1, 1.5, True):
        with pytest.raises(ValueError):
            mergesort_bound(invalid)


def test_direction_conflicts_advance_chronologically_without_fabricated_preferences():
    p, ranking, plan = scoring(row(12), choice=0)
    assert all(d["state"] == "direction_disagreement" and d["edge"] is None for d in ranking["decisions"])
    assert ranking["graph"]["order"] == [e["interval"]["id"] for e in p["events"]]
    for entry in plan["entries"]:
        c = context(entry)
        assert all(state == "direction_disagreement" for _, state in c["direct_relations"])
        assert c["unlisted_relations"] == "not_compared"


def test_cycle_relations_remain_unresolved_and_graph_tampering_is_rejected():
    r = row(9)
    p = partition(r)
    ids = [e["interval"]["id"] for e in p["events"]]
    decisions = [
        synthetic_decision(a, b, one_hot(0), one_hot(1))
        for a, b in ((ids[0], ids[1]), (ids[1], ids[2]), (ids[2], ids[0]))
    ]
    ranking = synthetic_ranking(p["events"], decisions)
    assert ranking["graph"]["cycles"] == [ids]
    plan = build_score_plan(r, p, ranking)
    assert all(
        state == "unresolved_cycle"
        for relations in plan["direct_relations"].values()
        for _, state in relations
    )
    broken = copy.deepcopy(ranking)
    broken["graph"]["ignored_cycle_edges"] = []
    with pytest.raises(ValueError, match="graph"):
        build_score_plan(r, p, broken)
    broken = copy.deepcopy(ranking)
    broken["decisions"][0]["state"] = "fabricated"
    with pytest.raises(ValueError, match="AB/BA"):
        build_score_plan(r, p, broken)


def test_only_direct_target_relations_and_original_question_are_inherited():
    r = row(12)
    p = partition(r)
    a, b, c, _ = [e["interval"]["id"] for e in p["events"]]
    decisions = [
        synthetic_decision(a, b, one_hot(0), one_hot(1)),
        synthetic_decision(b, c, one_hot(0), one_hot(1)),
    ]
    ranking = synthetic_ranking(p["events"], decisions)
    ranking["algorithm_order"] = ["ignored_fake_order"]
    plan = build_score_plan(r, p, ranking)
    assert plan["direct_relations"] == {
        "E1": [["E2", "target_preferred"]],
        "E2": [["E1", "preferred_over_target"], ["E3", "target_preferred"]],
        "E3": [["E2", "preferred_over_target"]],
        "E4": [],
    }
    by_id = {t["id"]: t for t in plan["windows"]}
    for entry in plan["entries"]:
        original = score_question(Interval(**by_id[entry["window"]]), entry["dimension"], query=r["query"])
        assert entry["question"]["query"].startswith(original["query"])
        assert entry["question"]["options"] == original["options"]
        assert entry["question"]["id"].startswith(VERSION + ":")
        assert context(entry)["target_event"] == entry["event"]
        assert "ignored_fake_order" not in entry["question"]["query"]
    assert plan["events"] == [["E1", 0, 3], ["E2", 3, 6], ["E3", 6, 9], ["E4", 9, 12]]


def test_no_old_local_score_parameters_or_values_can_influence_new_plan():
    for fn in (initial_plan, assemble_partition, rank_events, build_score_plan, export_scores):
        assert not {"l1", "old_scores", "local_scores", "old_plan"} & set(inspect.signature(fn).parameters)
    assert "weights" not in inspect.signature(build_score_plan).parameters
    r = row(6)
    first = scoring(r)
    r.update({"l1": "must not read", "local_scores": {"w00000": 999}, "qa_source": "/absent/l1.json"})
    assert scoring(r) == first
    with pytest.raises(ValueError, match="exact original query"):
        initial_plan(r | {"query_condition": "changed"})
    _, ranking, plan = scoring(row(6, "mrhisum"))
    assert all("User request:" not in q["query"] for q in ranking["questions"])
    assert all("User request:" not in e["question"]["query"] for e in plan["entries"])


def test_export_all_fresh_unknowns_and_known_weight_renormalization():
    r = row(6.5)
    _, _, plan = scoring(r)
    responses = {e["question"]["id"]: one_hot(6, 7) for e in plan["entries"]}
    pred = export_scores(plan, responses, weights(), r["duration"], 2)
    assert pred["condition"] == PRIMARY and len(pred["fresh_windows"]) == 3
    assert not pred["old_score_fallback_used"] and not pred["event_score_offsets_applied"]
    assert all(x["score"] is None and x["first_scored"] for x in pred["local"])
    assert all(x["score"] == -1 and x["unknown_fraction"] == 1 for x in pred["dense"])
    assert pred["dense"][-1]["end"] == 6.5
    first = plan["entries"][0]
    responses[first["question"]["id"]] = one_hot(4, 7)
    pred = export_scores(plan, responses, weights(), r["duration"], 2)
    assert pred["local"][0]["score"] == 4
    assert pred["local"][0]["known_dimensions"] == ["outcome"]
    assert pred["local"][0]["known_weight_mass"] == pytest.approx(0.2)
    assert pred["dense"][1]["score"] == pytest.approx(1.5)
    assert all(x["score"] is None for x in pred["local"][1:])
    assert json.loads(json.dumps(pred)) == pred


def test_missing_extra_malformed_or_duplicate_scoring_answers_never_fallback():
    r = row(6)
    _, _, plan = scoring(r)
    answers = {e["question"]["id"]: one_hot(1, 7) for e in plan["entries"]}
    for bad in ({}, answers | {"extra": one_hot(1, 7)}):
        with pytest.raises(ValueError, match="Exactly one fresh"):
            export_scores(plan, bad, weights(), r["duration"], 2)
    with pytest.raises(ValueError, match="Invalid option probabilities"):
        export_scores(plan, answers | {next(iter(answers)): [float("nan")] * 7}, weights(), r["duration"], 2)
    changed = copy.deepcopy(plan)
    changed["entries"].append(changed["entries"][0])
    with pytest.raises(ValueError, match="Exactly one fresh"):
        export_scores(changed, answers, weights(), r["duration"], 2)


def test_modified_partition_gaps_and_omissions_are_rejected():
    r = row(15)
    p = partition(r)
    for altered in (p["events"][1:], list(reversed(p["events"])), p["events"] + p["events"][:1]):
        with pytest.raises(ValueError):
            rank_events(r, altered, lambda q: pytest.fail("Invalid partition must fail before asking"))
    changed = copy.deepcopy(p)
    changed["windows"][-1]["end"] -= 0.1
    with pytest.raises(ValueError, match="grid changed"):
        build_score_plan(r, changed, {"decisions": [], "graph": {}})
