"""User-requested read-only interim QV evaluation; no inference or scheduler changes."""

import json
import os
import sys
import time
from pathlib import Path

import numpy as np

from highlightjev.campaign import read
from highlightjev.contracts import file_digest, write_json
from highlightjev.evaluate_l1 import validate_dense
from highlightjev.full_eval import summarize


def main():
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preview required")
    output = Path(__file__).parent
    original = Path("/ssd/linyifei/highlightjev/runs/l1_full_qv1550_mr1888_20261113_fast_v1")
    repair = Path("/ssd/linyifei/highlightjev/runs/l1_qv_tail_repair26_20261113_v1")
    if (output / "results.json").exists():
        raise FileExistsError("Preserve the already evaluated snapshot")
    spec, binding = read(original / "scope.json"), read(original / "evaluation_binding.json")
    authorization = read(output / "preview_authorization.json")
    for path, sha in ((original / "scope.json", authorization["main_scope_sha256"]),
                      (repair / "scope.json", authorization["repair_scope_sha256"]),
                      (repair / "preparation.json", authorization["repair_preparation_sha256"])):
        if file_digest(path) != sha:
            raise ValueError("Frozen scope changed")
    for group in ("files", "sources"):
        for path, sha in read(repair / "preparation.json")[group].items():
            if file_digest(repair / path) != sha:
                raise ValueError("Repair was not frozen before preview")
    rows = [r for r in spec["cases"] if r["dataset"] == "qv"]
    if len(rows) != 1550 or len({r["qid"] for r in rows}) != 1550:
        raise ValueError("Expected all original QV validation queries")
    predictions, baselines, frozen, details = {}, {}, {}, {}
    for row in rows:
        key = row["key"]
        folder = original / "cases" / key
        receipt = folder / "complete.json"
        baseline = Path(row["historical_prediction"])
        if file_digest(baseline) != binding["files_sha256"][str(baseline)]:
            raise ValueError("Original REZE prediction changed")
        frozen[str(baseline)] = file_digest(baseline)
        old = read(baseline)["prediction"]
        if any(old[field] != row[field] for field in ("qid", "vid", "query")):
            raise ValueError("REZE identity mismatch")
        baselines[key] = old["pred_saliency_scores"]
        if receipt.exists():
            data = read(receipt)
            frozen[str(receipt)] = file_digest(receipt)
            for name, sha in data["files"].items():
                path = folder / name
                if file_digest(path) != sha:
                    raise ValueError("Original completed prediction changed")
                frozen[str(path)] = sha
            predictions[key] = validate_dense(read(folder / "dense.json"), row["duration"], 2)
            details[key] = {"status": "complete", "windows": data["windows"],
                            "all_unknown_windows": data["all_unknown_windows"]}
        else:
            failure = folder / "failure.json"
            if not failure.exists() or read(failure).get("model_calls") != 0:
                raise ValueError("A QV case is still pending, or has an undeclared model failure")
            predictions[key] = None
            frozen[str(failure)] = file_digest(failure)
            details[key] = {"status": "input_failure", "metric_policy": "zero_credit"}
    failures = [r["key"] for r in rows if predictions[r["key"]] is None]
    if set(failures) != {r["key"] for r in read(repair / "scope.json")["cases"]}:
        raise ValueError("Interim failures differ from the frozen repair list")
    for source in (Path(__file__), original / "scope.json", original / "evaluation_binding.json",
                   Path(binding["qv_official_source"]) / "standalone_eval/eval.py"):
        frozen[str(source)] = file_digest(source)
    write_json(output / "prediction_freeze.json", {"files": frozen, "cases": details,
        "qv_scope": 1550, "complete": 1524, "input_failures": failures,
        "labels_not_yet_parsed_by_this_preview": True,
        "remaining_repair_inputs_frozen_before_preview": True,
        "repair_preparation_sha256": authorization["repair_preparation_sha256"]})
    label_path = Path(binding["qv_labels"])
    if file_digest(label_path) != binding["qv_labels_sha256"]:
        raise ValueError("Frozen QV labels changed")
    write_json(output / "label_access_receipt.json", {"time": time.time(), "label_path": str(label_path),
        "label_sha256": binding["qv_labels_sha256"], "preview_only": True,
        "combined_auto_evaluation_gate_unchanged": True,
        "pending_repair_may_not_be_retuned_on_this_snapshot": True})
    sys.path.insert(0, binding["qv_official_source"])
    from standalone_eval import eval as qv
    if Path(qv.__file__).resolve() != Path(binding["qv_official_source"]) / "standalone_eval/eval.py":
        raise ValueError("Wrong official evaluator")
    labels = {str(r["qid"]): r for r in (json.loads(line) for line in label_path.read_text().splitlines())}
    per_case = {}
    for row in rows:
        label, key = labels[str(row["qid"])], row["key"]
        if any(label[field] != row[field] for field in ("vid", "query", "duration")):
            raise ValueError("Label identity mismatch")
        truth = qv.mk_gt_scores(label) >= 4
        item = {}
        for arm, values in (("L1_4B", predictions[key]), ("REZE_8B", baselines[key])):
            if values is None:
                item[arm] = {"VeryGood_mAP": 0.0, "VeryGood_Hit1": 0.0}
                continue
            values = np.asarray(values)
            if len(values) != len(truth) or not np.isfinite(values).all():
                raise ValueError("Incomplete or nonfinite score grid")
            aps = [qv.compute_ap_from_tuple((0, j, truth[:, j], values))[2] for j in range(3)]
            item[arm] = {"VeryGood_mAP": 100 * float(np.mean(aps)),
                         "VeryGood_Hit1": 100 * float(truth[int(np.argmax(values))].max())}
        per_case[key] = item
    valid = [r for r in rows if predictions[r["key"]] is not None]
    summary = {"full1550_failure_zero": summarize(per_case, rows),
               "common_valid1524_supplementary": summarize({r["key"]: per_case[r["key"]] for r in valid}, valid)}
    for path, sha in frozen.items():
        if file_digest(path) != sha:
            raise ValueError("Snapshot inputs changed during CPU evaluation")
    complete_values = [details[r["key"]] for r in valid]
    diagnostics = {"all_unknown_windows": sum(v["all_unknown_windows"] for v in complete_values),
        "total_windows": sum(v["windows"] for v in complete_values),
        "all_unknown_cases": sum(v["all_unknown_windows"] == v["windows"] for v in complete_values),
        "constant_dense_cases": sum(max(predictions[r["key"]]) - min(predictions[r["key"]]) < 1e-8 for r in valid)}
    result = {"kind": "interim_before_26_case_repair", "units": "percent", "summary": summary,
        "input_failures": failures, "per_case": per_case, "diagnostics": diagnostics,
        "model_calls": 0, "gpu_allocations": 0, "predictions_modified": 0,
        "grounding_measured": False, "final_repaired_result": False,
        "comparison_limit": "Same QV IDs and native metric; 4B/8B model and sampling differ, not a single-variable value ablation"}
    write_json(output / "results.json", result)
    write_json(output / "complete.json", {"status": "complete", "results_sha256": file_digest(output / "results.json"),
        "snapshot_sha256": file_digest(output / "prediction_freeze.json"), "new_model_calls": 0,
        "original_predictions_unchanged": True, "repair_inputs_unchanged": True})
    print(json.dumps({"summary": summary, "diagnostics": diagnostics}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
