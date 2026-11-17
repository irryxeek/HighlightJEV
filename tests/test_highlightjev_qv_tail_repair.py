"""Real-media/native-grid repair contracts, with no model or GPU execution."""

import copy
import json
import signal
import sys
from types import ModuleType, SimpleNamespace

import pytest

from highlightjev.contracts import DIMENSIONS, ScoredInterval, dense_export, file_digest, windows, write_json
from highlightjev.dataset_input import question_items
from highlightjev.evaluate_l1 import validate_dense
from highlightjev.qv_tail_repair import annotation_grid, check_preserved, tail_contract, verify_failed_only


@pytest.mark.parametrize("annotation,observed", [(128, 126.459667), (136, 134.501033), (138, 136.413793)])
def test_real_partial_native_bin_retains_clip_id_without_changing_scores(annotation, observed):
    source = [ScoredInterval(t, {d: {"score": 1.0 + i % 4} for d in DIMENSIONS})
              for i, t in enumerate(windows(observed, 3))]
    real = dense_export(source, observed)
    unchanged = copy.deepcopy(real)
    exported = annotation_grid(real, annotation, observed)
    assert real == unchanged
    assert validate_dense(exported, annotation, 2) == [r["score"] for r in real]
    assert len(exported) == annotation // 2
    assert exported[-1]["observed_end"] == observed
    assert exported[-1]["observed_fraction"] == pytest.approx((observed - annotation + 2) / 2)
    assert all(c["observed_fraction"] == 1 for c in exported[:-1])


@pytest.mark.parametrize("annotation,observed", [(136, 134), (136, 133.9), (136, 136.2), (135, 134.9),
                                                 (136, float("nan")), (0, 0)])
def test_missing_whole_cells_or_invalid_extents_still_fail(annotation, observed):
    with pytest.raises(ValueError):
        tail_contract(annotation, observed)


def test_empty_three_second_tail_is_not_queried_or_filled():
    row = {"key": "qv_test", "duration": 136, "query_condition": "A player speaks."}
    nominal = question_items(row)
    corrected = question_items(row | {"duration": 134.501033})
    assert len(nominal) - len(corrected) == 5
    assert corrected[-1]["interval"]["start"] == 132
    assert corrected[-1]["interval"]["end"] == 134.501033
    assert all(r["interval"]["start"] < 134.501033 for r in corrected)
    # Only the partial final real window changes; preceding prompts are identical.
    assert corrected[:-5] == nominal[:len(corrected) - 5]
    assert tail_contract(136, 134.501033)["entirely_unobserved_l1_windows_removed"] == 1


def test_unknown_is_not_converted_to_numeric_evidence_for_partial_tail():
    real = dense_export([ScoredInterval(t, {d: {"score": None} for d in DIMENSIONS})
                         for t in windows(3.2, 3)], 3.2)
    exported = annotation_grid(real, 4, 3.2)
    assert [r["score"] for r in exported] == [-1, -1]
    assert all(r["unknown_fraction"] == 1 for r in exported)
    with pytest.raises(ValueError, match="invented"):
        annotation_grid(real[:1], 4, 3.2)
    bad = copy.deepcopy(real)
    bad[0]["start"] = 0.1
    with pytest.raises(ValueError, match="temporal origin"):
        annotation_grid(bad, 4, 3.2)


def failure_fixture(root):
    original = root / "original"
    original.mkdir()
    write_json(original / "scope.json", {})
    rows = []
    for i in range(26):
        folder = original / "cases" / f"qv_{i}"
        folder.mkdir(parents=True)
        failure = folder / "failure.json"
        write_json(failure, {"model_calls": 0, "status": "input_failure"})
        rows.append({"key": f"qv_{i}", "dataset": "qv", "reuse": None,
                     "failure_path": str(failure), "failure_sha256": file_digest(failure)})
    write_json(root / "frozen_failed_cases.json", {"source": str(original), "cases": rows,
               "source_scope_sha256": file_digest(original / "scope.json")})
    return original


def test_completed_case_is_never_eligible_for_failed_only_recovery(tmp_path):
    original = failure_fixture(tmp_path)
    assert len(verify_failed_only(tmp_path)[0]["cases"]) == 26
    write_json(original / "cases/qv_0/complete.json", {"status": "complete"})
    with pytest.raises(ValueError, match="Never rerun"):
        verify_failed_only(tmp_path)


def test_changed_failure_and_changed_previous_prediction_stop_repair(tmp_path):
    original = failure_fixture(tmp_path)
    write_json(original / "cases/qv_0/failure.json", {"model_calls": 1, "status": "input_failure"})
    with pytest.raises(ValueError, match="zero-call"):
        verify_failed_only(tmp_path)
    prediction = tmp_path / "old_dense.json"
    prediction.write_text("old scores")
    write_json(tmp_path / "preserved_predictions.json", {"files": {str(prediction): file_digest(prediction)}})
    check_preserved(tmp_path)
    prediction.write_text("changed scores")
    with pytest.raises(ValueError, match="Previously completed"):
        check_preserved(tmp_path)


def test_launcher_caps_own_worker_without_retry_or_touching_other_processes(tmp_path, monkeypatch):
    import highlightjev.qv_tail_repair as repair
    import highlightjev.run as runner

    spec = {"max_queue_seconds": 100, "max_seconds_per_worker": 20, "max_stall_seconds": 600,
            "model": "unused", "min_free_disk_bytes": 1}
    write_json(tmp_path / "model_manifest.json", {})
    write_json(tmp_path / "preparation.json", {})
    monkeypatch.setattr(repair, "verify_frozen", lambda root: spec)
    monkeypatch.setattr(repair.shutil, "disk_usage", lambda root: SimpleNamespace(free=10**12))
    monkeypatch.setattr(repair.subprocess, "check_output", lambda *args, **kwargs: "idle_GPU\n")
    monkeypatch.setattr(runner, "gpu_status", lambda uuid: {"selected_uuid": uuid})
    clock, killed, children = [0.0], [], []
    monkeypatch.setattr(repair.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(repair.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))

    class Child:
        pid = 987654

        def poll(self):
            return None

        def wait(self):
            return -9

    def spawn(*args, **kwargs):
        children.append(args)
        return Child()

    monkeypatch.setattr(repair.subprocess, "Popen", spawn)
    monkeypatch.setattr(repair.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    repair.queue(tmp_path)
    assert len(children) == 1
    assert killed == [(987654, signal.SIGKILL)]
    receipt = json.loads((tmp_path / "worker_exit.json").read_text())
    assert receipt["gpu_seconds"] <= spec["max_seconds_per_worker"]
    assert receipt["status"] == "failed" and receipt["retries"] == 0
    assert not (tmp_path / "evaluation.log").exists()
    with pytest.raises(FileExistsError):
        repair.queue(tmp_path)


def test_cpu_overlay_changes_only_failed_cases_and_preserves_original_full_denominator(tmp_path, monkeypatch):
    import numpy as np

    import highlightjev.qv_tail_repair as repair

    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "")
    original = tmp_path / "original"
    original.mkdir()
    rows = [{"key": f"qv_{i}", "qid": i, "vid": f"video_{i}", "query": "Test query", "duration": 4,
             "dataset": "qv", "source_video": "one"} for i in range(1550)]
    repair_rows = [r | {"duration": 3.2, "annotation_duration": 4} for r in rows[:26]]
    original_metrics = {r["key"]: {"L1_4B": {"VeryGood_mAP": 0.0 if i < 26 else 10.0,
                                             "VeryGood_Hit1": 0.0 if i < 26 else 20.0},
                                 "REZE_8B": {"VeryGood_mAP": 30.0, "VeryGood_Hit1": 40.0}}
                        for i, r in enumerate(rows)}
    old_summary = {"metrics": {"L1_4B": {"VeryGood_mAP": 10.0 * 1524 / 1550,
                                         "VeryGood_Hit1": 20.0 * 1524 / 1550}}}
    failures = [r["key"] for r in repair_rows]
    write_json(original / "results.json", {"per_case": {"qv": original_metrics},
        "case_status": {k: {"status": "input_failure"} for k in failures},
        "summary": {"qv": old_summary}, "input_failures": failures})
    old_hash = file_digest(original / "results.json")
    write_json(original / "complete.json", {"results_sha256": old_hash})
    write_json(original / "prediction_freeze.json", {"files": {}})
    write_json(original / "optimization_finalized.json", {})
    write_json(original / "optimization_costs.json", {"formal_attempts_actual": 1000})
    write_json(original / "scope.json", {"cases": rows})
    write_json(tmp_path / "worker_exit.json", {"status": "complete", "gpu_seconds": 100})
    (tmp_path / "worker").mkdir()
    write_json(tmp_path / "worker/complete.json", {"attempts": 52})
    labels = tmp_path / "labels.jsonl"
    labels.write_text("\n".join(json.dumps({k: row[k] for k in ("qid", "vid", "query", "duration")}) for row in rows))
    evaluator = tmp_path / "official"
    write_json(tmp_path / "evaluation_binding.json", {"files_sha256": {}, "qv_official_source": str(evaluator),
               "qv_labels": str(labels)})
    for row in repair_rows:
        folder = tmp_path / "cases" / row["key"]
        folder.mkdir(parents=True)
        cells = [{"start": i * 2, "end": i * 2 + 2, "score": 1.0, "failure_fraction": 0} for i in range(2)]
        write_json(folder / "dense_annotation.json", cells)
        write_json(folder / "complete.json", {"files": {"dense_annotation.json": file_digest(folder / "dense_annotation.json")}})
    fake_qv = ModuleType("standalone_eval.eval")
    fake_qv.__file__ = str(evaluator / "standalone_eval/eval.py")

    def truth(label):
        assert (tmp_path / "prediction_freeze.json").exists()
        return np.full((2, 3), 4)

    fake_qv.mk_gt_scores = truth
    fake_qv.compute_ap_from_tuple = lambda data: (data[0], data[1], 1.0)
    fake_package = ModuleType("standalone_eval")
    fake_package.eval = fake_qv
    monkeypatch.setitem(sys.modules, "standalone_eval", fake_package)
    monkeypatch.setitem(sys.modules, "standalone_eval.eval", fake_qv)
    monkeypatch.setattr(repair, "verify_frozen", lambda root: {"source_run": str(original), "cases": repair_rows})
    repair.evaluate(tmp_path)
    result = json.loads((tmp_path / "results.json").read_text())
    assert result["qv"]["n"] == 1550
    assert result["qv"]["metrics"]["L1_4B"]["VeryGood_mAP"] == pytest.approx((26 * 100 + 1524 * 10) / 1550)
    assert result["per_case"]["qv_26"] == original_metrics["qv_26"]
    assert result["per_case"]["qv_0"]["REZE_8B"] == original_metrics["qv_0"]["REZE_8B"]
    assert file_digest(original / "results.json") == old_hash
    assert not result["remaining_original_input_failures"]
