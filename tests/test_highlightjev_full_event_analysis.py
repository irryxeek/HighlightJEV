"""CPU-only regressions for durable first scoring and dynamic-call accounting."""

import copy
import json
import sys
from types import SimpleNamespace

import pytest

from highlightjev.campaign import atomic
from highlightjev.contracts import DIMENSIONS, digest, file_digest, write_json
from highlightjev.full_event_analysis import (
    ARM,
    OLD_ARMS,
    audit_calls,
    behavior,
    completed_score,
    coverage,
    evaluate,
    summarize_mechanisms,
)


def score_receipt(folder):
    files = {}
    cache = {"stages": {"first_score": {"queries": 5, "hits": 4, "misses": 1}}}
    for name in ("responses.json", "prediction.json", "score_plan.json", "cache_receipt.json"):
        path = folder / name
        write_json(path, cache if name == "cache_receipt.json" else {"synthetic_fixture": True})
        files[name] = file_digest(path)
    path = folder / "runtime_contracts.jsonl"
    path.write_text("")
    files[path.name] = file_digest(path)
    receipt = {"status": "complete", "key": "sample", "attempts": 5, "files": files}
    atomic(folder / "score_complete.json", receipt)
    return receipt


def test_score_receipt_survives_interrupted_case_completion(tmp_path):
    receipt = score_receipt(tmp_path)
    assert not (tmp_path / "complete.json").exists()
    assert completed_score(tmp_path, 5, "sample") == receipt
    assert completed_score(tmp_path / "unstarted", 5) is None
    (tmp_path / "responses.json").write_text("{}")
    with pytest.raises(ValueError, match="artifact changed"):
        completed_score(tmp_path, 5, "sample")


@pytest.mark.parametrize("mutation", ["count", "identity", "files", "cache"])
def test_score_receipt_rejects_incomplete_or_changed_contract(tmp_path, mutation):
    receipt = score_receipt(tmp_path)
    if mutation == "count":
        receipt["attempts"] = 4
    elif mutation == "identity":
        receipt["key"] = "different"
    elif mutation == "files":
        del receipt["files"]["score_plan.json"]
    else:
        write_json(
            tmp_path / "cache_receipt.json",
            {"stages": {"first_score": {"queries": 5, "hits": 3, "misses": 2}}},
        )
        receipt["files"]["cache_receipt.json"] = file_digest(tmp_path / "cache_receipt.json")
    atomic(tmp_path / "score_complete.json", receipt)
    with pytest.raises(ValueError):
        completed_score(tmp_path, 5, "sample")


def timeline_fixture():
    intervals = [{"id": "w00000", "start": 0, "end": 3}, {"id": "w00001", "start": 3, "end": 5}]
    plan = {
        "windows": intervals,
        "events": [{"id": "E1", "start": 0, "end": 5}],
        "entries": [
            {"window": w["id"], "dimension": d, "event": "E1", "question": {"id": w["id"] + ":" + d}}
            for w in intervals
            for d in DIMENSIONS
        ],
    }
    fresh = [
        {
            "interval": w,
            "dimensions": {
                d: {
                    "unknown": index == 1 and d == "affect",
                    "score": None if index == 1 and d == "affect" else 2,
                }
                for d in DIMENSIONS
            },
        }
        for index, w in enumerate(intervals)
    ]
    prediction = {
        "fresh_windows": fresh,
        "local": [{"interval": w, "score": 2, "known_weight_mass": 1.0} for w in intervals],
    }
    partition = {"decisions": [{"merge": True}]}
    ranking = {"decisions": [], "graph": {"cycles": [], "ignored_cycle_edges": []}}
    return plan, prediction, partition, ranking


def test_all_original_windows_dimensions_events_and_unknowns_are_counted():
    plan, prediction, partition, ranking = timeline_fixture()
    result = behavior(plan, prediction, partition, ranking, 5)
    assert result["coverage"] == {
        "expected_windows": 2,
        "scored_windows": 2,
        "scored_dimensions": 10,
        "covered_seconds": 5.0,
        "coverage_fraction": 1.0,
        "full_coverage": True,
    }
    assert result["partition"]["merge_rate_all_boundaries"] == 1
    assert result["dimensions"]["affect"]["unknown"] == 1
    assert result["dimensions"]["affect"]["known_score_mean"] == 2
    summary = summarize_mechanisms(
        [{"key": "complete", "source_video": "v1"}, {"key": "missing", "source_video": "v2"}],
        {"complete": result},
    )
    assert summary["complete_cases"] == 1 and summary["full_cases"] == 2
    assert summary["event_count_distribution"] == {1: 1}
    assert summary["dimensions"]["affect"]["unknown_rate"] == 0.5


@pytest.mark.parametrize(
    "mutation", ["drop_window", "missing_dimension", "repeat_question", "event_gap", "membership"]
)
def test_partial_or_inconsistent_full_timeline_fails(mutation):
    plan, prediction, _, _ = timeline_fixture()
    if mutation == "drop_window":
        prediction["fresh_windows"].pop()
    elif mutation == "missing_dimension":
        plan["entries"].pop()
    elif mutation == "repeat_question":
        plan["entries"][1]["question"] = plan["entries"][0]["question"]
    elif mutation == "event_gap":
        plan["events"][0]["start"] = 1
    else:
        plan["entries"][0]["event"] = "invented"
    with pytest.raises(ValueError):
        coverage(plan, prediction, 5)


def ledger_fixture(root):
    folder, shard = root / "cases/sample", root / "shard_0"
    folder.mkdir(parents=True)
    shard.mkdir()
    contracts, records, scoring = [], [], {}
    for attempt, phase in enumerate(("partition", "ranking", "first_score"), 1):
        question = {"id": f"dynamic:{phase}:sample", "query": phase, "options": ["a", "b"]}
        sha = digest(question)
        contract = {
            "qid": question["id"],
            "phase": phase,
            "question_sha256": sha,
            "input_ids_sha256": "a" * 64,
            "input_tokens": 17,
        }
        event = {
            "attempt": attempt,
            "phase": phase,
            "question": question,
            "question_sha256": sha,
            "input_tokens": 17,
        }
        contracts.append(contract)
        records.extend(
            [event | {"status": "started"}, event | {"status": "complete", "probabilities": [0.2, 0.8]}]
        )
        if phase == "first_score":
            scoring[question["id"]] = question
    contract_path, ledger_path = folder / "runtime_contracts.jsonl", shard / "requests.jsonl"
    contract_path.write_text("".join(json.dumps(row) + "\n" for row in contracts))
    ledger_path.write_text("".join(json.dumps(row) + "\n" for row in records))
    spec = {
        "cases": [{"key": "sample", "shard": 0}],
        "max_attempts_per_shard": [3],
        "max_attempts": 3,
        "max_logical_input_tokens": 51,
        "max_worker_starts": 1,
        "max_gpu_seconds": 60,
    }
    exits = {"worker_starts": 1, "gpu_seconds": 10}
    responses = {qid: [0.2, 0.8] for qid in scoring}
    return spec, exits, responses, scoring, records, contracts, ledger_path, contract_path


def test_dynamic_partition_ranking_and_scoring_all_count_toward_budget(tmp_path):
    spec, exits, responses, questions, _, _, _, _ = ledger_fixture(tmp_path)
    replay = {}
    cost = audit_calls(tmp_path, spec, exits, responses, questions, replay)
    assert cost["attempts"] == cost["successes"] == cost["runtime_contracts"] == 3
    assert cost["logical_input_tokens"] == 51
    assert len(replay) == 3
    assert cost["counts_per_phase"] == {
        phase: {"started": 1, "complete": 1} for phase in ("partition", "ranking", "first_score")
    }
    spec["max_attempts_per_shard"] = [2]
    with pytest.raises(ValueError, match="shard attempt cap"):
        audit_calls(tmp_path, spec, exits, responses, questions)


@pytest.mark.parametrize(
    "mutation",
    [
        "duplicate",
        "terminal",
        "question",
        "contract",
        "response",
        "phase",
        "shard",
        "contract_order",
        "prefix",
    ],
)
def test_unplanned_tampered_and_repeated_calls_fail(tmp_path, mutation):
    spec, exits, responses, questions, records, contracts, ledger_path, contract_path = ledger_fixture(
        tmp_path
    )
    if mutation == "duplicate":
        records.extend(copy.deepcopy(records[-2:]))
    elif mutation == "terminal":
        records.insert(2, copy.deepcopy(records[1]))
    elif mutation == "question":
        records[0]["question"] = records[0]["question"] | {"query": "changed"}
    elif mutation == "contract":
        contracts[0]["input_tokens"] = 16
    elif mutation == "response":
        responses[next(iter(responses))] = [0.1, 0.9]
    elif mutation == "phase":
        records[0]["phase"] = "first_score"
    elif mutation == "shard":
        spec["cases"][0]["shard"] = 1
    elif mutation == "contract_order":
        contracts.reverse()
    else:
        records[1]["prefix_sha256"] = "changed"
    ledger_path.write_text("".join(json.dumps(row) + "\n" for row in records))
    contract_path.write_text("".join(json.dumps(row) + "\n" for row in contracts))
    with pytest.raises(ValueError):
        audit_calls(tmp_path, spec, exits, responses, questions)


def test_unexecuted_contract_and_torn_tail_are_retained_without_fabricating_success(tmp_path):
    spec, exits, _, _, records, _, ledger_path, _ = ledger_fixture(tmp_path)
    ledger_path.write_text("".join(json.dumps(row) + "\n" for row in records[:-2]) + '{"status":"star')
    before = ledger_path.read_bytes()
    cost = audit_calls(tmp_path, spec, exits, {}, {})
    assert cost["attempts"] == cost["successes"] == 2
    assert cost["contracts_without_started_call"] == ["dynamic:first_score:sample"]
    assert len(cost["torn_ledger_tails"]) == 1
    assert ledger_path.read_bytes() == before
    ledger_path.write_bytes(before + b'\n{"status":"complete"}\n')
    with pytest.raises(ValueError, match="malformed ledger"):
        audit_calls(tmp_path, spec, exits, {}, {})


def test_failed_attempt_is_charged_and_scored_response_requires_success(tmp_path):
    spec, exits, responses, questions, records, _, ledger_path, _ = ledger_fixture(tmp_path)
    records[-1].update({"status": "failed", "error": "synthetic failure"})
    records[-1].pop("probabilities")
    ledger_path.write_text("".join(json.dumps(row) + "\n" for row in records))
    cost = audit_calls(tmp_path, spec, exits, {}, questions)
    assert cost["attempts"] == 3 and cost["failed"] == 1 and cost["logical_input_tokens"] == 51
    with pytest.raises(ValueError, match="no unique successful"):
        audit_calls(tmp_path, spec, exits, responses, questions)


def write_completed_case(root, row, ledger):
    from highlightjev.full_event_core import (
        assemble_partition,
        build_score_plan,
        export_scores,
        initial_plan,
        rank_events,
    )

    folder = root / "cases" / row["key"]
    folder.mkdir(parents=True)
    contracts = []
    phase_counts = {"partition": 0, "ranking": 0, "first_score": 0}

    def answer(question, phase):
        probability = {
            "partition": [0, 1, 0],
            "ranking": [0, 0, 1, 0, 0],
            "first_score": [0, 0, 1, 0, 0, 0, 0],
        }[phase]
        sha = digest(question)
        contracts.append(
            {
                "qid": question["id"],
                "phase": phase,
                "question_sha256": sha,
                "input_ids_sha256": "a" * 64,
                "input_tokens": 100,
            }
        )
        event = {
            "attempt": len(ledger) // 2 + 1,
            "phase": phase,
            "question": question,
            "question_sha256": sha,
            "input_tokens": 100,
            "prefix_sha256": "b" * 64,
        }
        ledger.extend(
            [event | {"status": "started"}, event | {"status": "complete", "probabilities": probability}]
        )
        phase_counts[phase] += 1
        return probability

    initial = initial_plan(row)
    partition = assemble_partition(
        initial, {e["question"]["id"]: answer(e["question"], "partition") for e in initial["questions"]}
    )
    ranking = rank_events(row, partition["events"], lambda q: answer(q, "ranking"))
    plan = build_score_plan(row, partition, ranking)
    responses = {e["question"]["id"]: answer(e["question"], "first_score") for e in plan["entries"]}
    weights = {"weights": dict.fromkeys(DIMENSIONS, 0.2), "fallback": False}
    write_json(root / "inputs" / row["key"] / "weights.json", weights)
    prediction = export_scores(plan, responses, weights, row["duration"], row["grid_seconds"])
    caches = {
        "feature_id": "synthetic",
        "prefix_sha256": "b" * 64,
        "stages": {
            phase: {"queries": n, "misses": int(n > 0), "hits": max(0, n - 1)}
            for phase, n in phase_counts.items()
        },
    }
    for name, value in (
        ("partition", partition),
        ("ranking", ranking),
        ("score_plan", plan),
        ("responses", responses),
        ("prediction", prediction),
        ("cache_receipt", caches),
    ):
        write_json(folder / (name + ".json"), value)
    (folder / "runtime_contracts.jsonl").write_text("".join(json.dumps(c) + "\n" for c in contracts))
    required = (
        "score_plan.json",
        "responses.json",
        "prediction.json",
        "cache_receipt.json",
        "runtime_contracts.jsonl",
    )
    atomic(
        folder / "score_complete.json",
        {
            "status": "complete",
            "key": row["key"],
            "attempts": len(responses),
            "files": {name: file_digest(folder / name) for name in required},
        },
    )
    # Exercise independent scoring durability on the first case; all others have a full receipt.
    if row["key"] != "qv_0":
        atomic(
            folder / "complete.json",
            {
                "status": "complete",
                "key": row["key"],
                "attempts": sum(phase_counts.values()),
                "files": {path.name: file_digest(path) for path in folder.iterdir()},
            },
        )


@pytest.mark.parametrize("completed_cases", [0, 1, 40])
def test_full_evaluator_replays_dynamic_stages_and_preserves_forty_case_zero_credit_denominator(
    tmp_path, monkeypatch, completed_cases
):
    """Exercise the real evaluator without models, labels or a private dataset dependency."""
    import highlightjev.full_event_analysis as analysis

    root, reference, project, archive = (tmp_path / name for name in ("run", "old", "project", "archive"))
    root.mkdir()
    reference.mkdir()
    cases = [
        {
            "key": f"{dataset}_{i}",
            "dataset": dataset,
            "duration": 6,
            "grid_seconds": 1,
            "query": "original request",
            "query_condition": "original request",
            "vid": f"{dataset}_{i}",
            "source_video": f"{dataset}_source{i % 6 if dataset == 'qv' else i}",
            "shard": 0,
        }
        for dataset in ("qv", "mrhisum")
        for i in range(20)
    ]
    spec = {
        "cases": cases,
        "max_attempts_per_shard": [520],
        "max_attempts": 520,
        "max_logical_input_tokens": 52000,
        "max_worker_starts": 1,
        "max_gpu_seconds": 60,
    }
    old_curves, old_metrics = {}, {}
    for row in cases:
        folder = root / "inputs" / row["key"]
        folder.mkdir(parents=True)
        curves = {arm: [1.0] * row["duration"] for arm in OLD_ARMS}
        old_curves[row["key"]] = curves
        metric_names = (
            ("VeryGood_mAP", "VeryGood_Hit1") if row["dataset"] == "qv" else ("mAP50", "mAP15", "F1")
        )
        old_metrics[row["key"]] = {arm: dict.fromkeys(metric_names, 1.0) for arm in OLD_ARMS}
        write_json(folder / "reference_curves.json", curves)
    ledger = []
    for row in cases[:completed_cases]:
        write_completed_case(root, row, ledger)
    if ledger:
        (root / "shard_0").mkdir()
        (root / "shard_0/requests.jsonl").write_text("".join(json.dumps(row) + "\n" for row in ledger))
    write_json(reference / "frozen_curves.json", old_curves)
    write_json(reference / "results.json", {"per_case": old_metrics})
    write_json(root / "all_workers_exited.json", {"exits": {}, "worker_starts": 0, "gpu_seconds": 0})
    labels = tmp_path / "empty_labels.jsonl"
    labels.write_text("")
    module = SimpleNamespace(ARCHIVE=archive, PROJECT=project, REFERENCE=reference, verify=lambda _: spec)
    monkeypatch.setitem(sys.modules, "highlightjev.full_event_experiment", module)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "")
    monkeypatch.setattr(analysis, "verify_prior", lambda _: None)

    class EmptyLabels:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def __getitem__(self, key):
            return {"change_points": [[0, 5]], "gt_summary": [0] * 6}

    runtime = (
        {"qv_labels": str(labels), "mr_labels": "unused"},
        None,
        {
            "torch": SimpleNamespace(cuda=SimpleNamespace(is_initialized=lambda: False)),
            "summary_metric": lambda curve, *args: {
                "summary": [0] * 6,
                "prediction_length": 6,
                "F1": curve[0],
            },
        },
        SimpleNamespace(File=lambda *args: EmptyLabels()),
        None,
    )

    def checked_runtime(_):
        assert (root / "prediction_freeze.json").exists()
        assert (root / "frozen_curves.json").exists()
        return runtime

    def case_metrics(row, curves, *args):
        metrics = ("VeryGood_mAP", "VeryGood_Hit1") if row["dataset"] == "qv" else ("mAP50", "mAP15", "F1")
        return {
            arm: dict.fromkeys(metrics, 0.0 if values is None else values[0])
            for arm, values in curves.items()
        }

    monkeypatch.setattr(analysis, "checked_runtime", checked_runtime)
    monkeypatch.setattr(analysis, "official_case_metrics", case_metrics)
    result = evaluate(root)
    assert result["total"] == len(result["per_case"]) == 40
    assert len(result["missing"]) == 40 - completed_cases
    assert result["completed"] == completed_cases
    assert result["status"] == ("complete" if completed_cases == 40 else "partial")
    assert result["quality_comparison_valid"] == (completed_cases == 40)
    assert result["cost"]["attempts"] == 13 * completed_cases
    for dataset in ("qv", "mrhisum"):
        new_score = min(20, completed_cases) / 10 if dataset == "qv" else max(0, completed_cases - 20) / 10
        assert all(value == new_score for value in result["summary"][dataset][ARM].values())
        assert all(value == 1 for value in result["summary"][dataset][OLD_ARMS[0]].values())
        for value in result["paired_first_event_score_minus"][dataset][OLD_ARMS[0]].values():
            assert value["n_cases"] == 20 and value["mean_pp"] == pytest.approx(new_score - 1)
    assert (archive / "verification_receipt.json").exists()
    assert (project / "docs/highlightjev_full_event_first_qv20_mr20_results_2026-11-17.md").exists()
