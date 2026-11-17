"""Regression contracts: only explicit preference content may differ across arms."""

import copy
import json
from pathlib import Path

import pytest

from highlightjev.campaign import read
from highlightjev.contracts import DIMENSIONS, digest
from highlightjev.event_context_score import ARMS, BASELINE, event_context, export_arm, make_plan
from highlightjev.event_rank import pair_decision

REFERENCE = Path("/ssd/linyifei/highlightjev/runs/event_rank_qv20_mr20_20261117_v1")
WEIGHTS = Path("/ssd/linyifei/highlightjev/runs/qa_context_full_qv1550_mr1888_20261117_v1")


def fixture(key=None):
    rows = read(REFERENCE / "scope.json")["cases"]
    row = next(r for r in rows if r["key"] == key) if key else rows[0]
    folder = REFERENCE / "inputs" / row["key"]
    old = read(folder / "event_plan.json")
    ranking = read(REFERENCE / "cases" / row["key"] / "ranking.json")
    l1 = read(Path(row["qa_source"]) / "l1.json")
    plan = make_plan(row, old, ranking, l1, read(Path(row["qa_input_source"]) / "questions.json"))
    weights = read(WEIGHTS / "cases" / row["key"] / "weights.json")
    return row, old, ranking, l1, plan, weights


def responses_from_old(plan, arm, l1):
    by_id = {w["interval"]["id"]: w for w in l1}
    return {
        e["question"]["id"]: by_id[e["window"]]["dimensions"][e["dimension"]]["probabilities"]
        for e in plan["entries"][arm]
    }


def test_full_scope_counts_prefix_options_and_identity_export():
    counts = {"qv": 0, "mrhisum": 0}
    for r in read(REFERENCE / "scope.json")["cases"]:
        row, _, _, l1, plan, weights = fixture(r["key"])
        counts[row["dataset"]] += len(plan["targets"])
        originals = {
            (e["interval"]["id"], e["dimension"]): e["question"]
            for e in read(Path(row["qa_input_source"]) / "questions.json")
        }
        for a, b in zip(plan["entries"][ARMS[0]], plan["entries"][ARMS[1]], strict=True):
            old = originals[a["window"], a["dimension"]]
            assert a["question"]["options"] == b["question"]["options"] == old["options"]
            assert a["question"]["query"].startswith(old["query"])
            shared_a, ca = a["question"]["query"].split("Event context: ")
            shared_b, cb = b["question"]["query"].split("Event context: ")
            assert shared_a == shared_b
            ca, cb = json.loads(ca), json.loads(cb)
            assert ca.pop("prior_comparisons") == []
            assert cb.pop("prior_comparisons") == plan["relations"]
            assert ca == cb
            assert a["old_question_sha256"] == b["old_question_sha256"] == digest(old)
        pred = export_arm(
            plan,
            ARMS[0],
            responses_from_old(plan, ARMS[0], l1),
            l1,
            weights,
            row["duration"],
            row["grid_seconds"],
        )
        old_curve = read(REFERENCE / "inputs" / row["key"] / "reference_curves.json")[BASELINE]
        assert [c["score"] for c in pred["dense"]] == old_curve
        assert json.loads(json.dumps(pred)) == pred
    assert counts == {"qv": 139, "mrhisum": 137}


def test_unknown_uncompared_event_retained_without_fake_model_answer():
    _, _, _, _, plan, _ = fixture("qv_6223")
    assert "w00046" in plan["targets"]
    eid = plan["members"]["w00046"]
    pairs = [p for p in plan["relations"] if eid in (p["a"], p["b"])]
    assert len(pairs) == 4 and all(p["state"] == "not_compared" for p in pairs)
    assert all("preferred" not in p for p in pairs)


def test_no_old_anchor_or_completed_total_order_leaks():
    _, old, ranking, _, _, _ = fixture()
    first = event_context(old, ranking)
    altered = copy.deepcopy(old)
    altered["baseline_order"].reverse()
    altered["local_scores"] = {"secret": 999}
    for e in altered["candidates"]:
        e["anchor"] = 999
    changed = copy.deepcopy(ranking)
    changed["graph"]["order"].reverse()
    assert event_context(altered, changed) == first


def test_tie_and_conflict_do_not_become_preferences():
    _, old, ranking, _, _, _ = fixture()
    altered = copy.deepcopy(ranking)
    for i, (p, _) in enumerate(zip(old["pairs"], ranking["decisions"], strict=True)):
        values = [0, 0, 1, 0, 0] if i % 2 == 0 else [1, 0, 0, 0, 0]
        altered["decisions"][i] = pair_decision(p, {p["ab"]: values, p["ba"]: values})
    _, relations, _ = event_context(old, altered)
    assert all("preferred" not in p for p in relations)
    assert {"tie", "direction_disagreement"} <= {p["state"] for p in relations}


def test_cycles_and_tampered_saved_decision():
    _, old, ranking, _, _, _ = fixture()
    changed = copy.deepcopy(ranking)
    chosen = next(d["edge"] for d in changed["decisions"] if d["edge"])
    changed["graph"]["ignored_cycle_edges"] = [chosen]
    _, relations, aliases = event_context(old, changed)
    assert any(p["state"] == "unresolved_cycle" and "preferred" not in p for p in relations)
    changed["decisions"][0]["state"] = "fabricated"
    with pytest.raises(ValueError, match="AB/BA"):
        event_context(old, changed)


def test_only_targets_change_unknown_renormalization_and_no_forced_monotonicity():
    row, _, _, l1, plan, weights = fixture()
    responses = responses_from_old(plan, ARMS[0], l1)
    for e in plan["entries"][ARMS[0]]:
        responses[e["question"]["id"]] = [0, 0, 0, 0, 0, 0, 1]
    pred = export_arm(plan, ARMS[0], responses, l1, weights, row["duration"], row["grid_seconds"])
    original = export_arm(
        plan,
        ARMS[1],
        responses_from_old(plan, ARMS[1], l1),
        l1,
        weights,
        row["duration"],
        row["grid_seconds"],
    )
    for a, b in zip(pred["local"], original["local"], strict=True):
        if a["rescored"]:
            assert a["score"] is None and a["known_weight_mass"] == 0
        else:
            assert a == b
    first = plan["entries"][ARMS[0]][0]
    responses[first["question"]["id"]] = [0, 0, 1, 0, 0, 0, 0]
    pred = export_arm(plan, ARMS[0], responses, l1, weights, row["duration"], row["grid_seconds"])
    item = next(x for x in pred["local"] if x["interval"]["id"] == first["window"])
    assert item["score"] == 2
    assert item["known_dimensions"] == [DIMENSIONS[0]]


def test_missing_extra_and_malformed_answers_fail():
    row, _, _, l1, plan, weights = fixture()
    answers = responses_from_old(plan, ARMS[0], l1)
    for changed in ({}, answers | {"extra": [1, 0, 0, 0, 0, 0, 0]}):
        with pytest.raises(ValueError, match="Exactly one"):
            export_arm(plan, ARMS[0], changed, l1, weights, row["duration"], row["grid_seconds"])
    answers[next(iter(answers))] = [float("nan")] * 7
    with pytest.raises(ValueError, match="Invalid option probabilities"):
        export_arm(plan, ARMS[0], answers, l1, weights, row["duration"], row["grid_seconds"])


def test_completed_arm_survives_missing_case_receipt_and_incomplete_other_arm(tmp_path):
    from highlightjev.campaign import atomic
    from highlightjev.contracts import file_digest, write_json
    from highlightjev.event_context_analysis import completed_arm

    arm = ARMS[0]
    files = {}
    for kind in ("responses", "prediction"):
        p = tmp_path / f"{arm}_{kind}.json"
        write_json(p, {"synthetic_contract_fixture": True})
        files[p.name] = file_digest(p)
    receipt = {
        "status": "complete",
        "attempts": 5,
        "files": files,
        "cache_receipt": {
            "cache": {"queries": 5, "misses": 1, "hits": 4},
            "feature_id": "fixed",
            "prefix_sha256": "fixed",
        },
    }
    atomic(tmp_path / f"{arm}_complete.json", receipt)
    assert not (tmp_path / "cache_receipt.json").exists()
    assert completed_arm(tmp_path, arm, 5) == receipt
    assert completed_arm(tmp_path, ARMS[1], 5) is None
    (tmp_path / f"{arm}_responses.json").write_text("{}")
    with pytest.raises(ValueError, match="artifact changed"):
        completed_arm(tmp_path, arm, 5)


def test_behavior_identity_then_unknown_transition():
    from highlightjev.event_context_analysis import behavior

    row, _, _, l1, plan, weights = fixture()
    predictions = {
        a: export_arm(
            plan, a, responses_from_old(plan, a, l1), l1, weights, row["duration"], row["grid_seconds"]
        )
        for a in ARMS
    }
    report = behavior(plan, predictions)
    assert report["counts"]["weighted_score_changed"] == 0
    assert report["counts"]["known_weight_mass_changed"] == 0
    assert not report["curve_changed_B_vs_A"]
    assert all(e["within_event_centered_max_change"] in (None, 0) for e in report["events"])
    answers = responses_from_old(plan, ARMS[1], l1)
    for entry in plan["entries"][ARMS[1]]:
        answers[entry["question"]["id"]] = [0, 0, 0, 0, 0, 0, 1]
    predictions[ARMS[1]] = export_arm(
        plan, ARMS[1], answers, l1, weights, row["duration"], row["grid_seconds"]
    )
    report = behavior(plan, predictions)
    assert sum(v["U_transitions_A_to_B"].get("known_to_U", 0) for v in report["dimensions"].values()) > 0
    assert report["counts"]["known_weight_mass_changed"] > 0


def test_ledger_torn_tail_is_recorded_but_interior_damage_is_rejected(tmp_path):
    from highlightjev.event_context_analysis import ledger_rows

    p = tmp_path / "requests.jsonl"
    raw = b'{"status":"started"}\n{"status":"compl'
    p.write_bytes(raw)
    rows, torn = ledger_rows(p)
    assert rows == [{"status": "started"}] and torn["line"] == 2
    assert p.read_bytes() == raw
    p.write_bytes(raw + b'\n{"status":"complete"}\n')
    with pytest.raises(ValueError, match="malformed ledger"):
        ledger_rows(p)
