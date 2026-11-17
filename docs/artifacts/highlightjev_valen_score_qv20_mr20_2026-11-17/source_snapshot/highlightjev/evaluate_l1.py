"""CPU-only native evaluation after all dataset workers exit and predictions freeze."""

import argparse
import importlib.util
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

from .contracts import file_digest, write_json
from .process_guard import worker_is_alive


def read(path):
    return json.loads(Path(path).read_text())


def validate_dense(cells, duration, step):
    if len(cells) != math.ceil(duration / step):
        raise ValueError("Incomplete native timeline")
    for i, c in enumerate(cells):
        if (c["start"] != i * step or c["end"] != min(duration, (i + 1) * step)
                or not math.isfinite(c["score"]) or not -1 <= c["score"] <= 5
                or c["failure_fraction"] != 0):
            raise ValueError("Malformed complete prediction")
    return [c["score"] for c in cells]


def paired_interval(values):
    v = np.asarray(values, dtype=float)
    draws = np.random.default_rng(42).integers(0, len(v), size=(10000, len(v)))
    return {"mean_pp": float(v.mean()), "bootstrap_95ci_pp": np.quantile(
        v[draws].mean(axis=1), [0.025, 0.975]).tolist(), "n": len(v), "seed": 42,
        "draws": 10000, "exploratory": True,
        "improved": int((v > 1e-9).sum()), "worse": int((v < -1e-9).sum())}


def evaluate(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Evaluation requires explicit CPU-only visibility")
    spec, binding, exits = (read(root / p) for p in
                            ("scope.json", "evaluation_binding.json", "all_workers_exited.json"))
    for receipt in exits["exits"].values():
        if worker_is_alive(root, receipt):
            raise RuntimeError("Worker PID still exists; check before reading labels")
    for path, sha in binding["files_sha256"].items():
        if file_digest(path) != sha:
            raise ValueError(f"Evaluation binding changed: {path}")
    if file_digest(binding["mr_labels"]) != binding["mr_labels_sha256"]:
        raise ValueError("Mr.HiSum annotation changed")
    predictions, frozen, details, costs = {}, {}, {}, []
    for i in range(4):
        ledger_path = root / f"shard_{i}" / "requests.jsonl"
        records = [json.loads(line) for line in ledger_path.read_text().splitlines()] if ledger_path.exists() else []
        starts = [r for r in records if r["status"] == "started"]
        done = [r for r in records if r["status"] == "complete"]
        failed = [r for r in records if r["status"] == "failed"]
        if len({r["attempt"] for r in starts}) != len(starts):
            raise ValueError("Duplicate charged attempt")
        costs.append({"shard": i, "attempts": len(starts), "successes": len(done), "failures": len(failed),
            "unfinished": len(starts) - len(done) - len(failed),
            "logical_input_tokens": sum(r["input_tokens"] for r in starts),
            "gpu_seconds": exits["exits"].get(str(i), {}).get("worker_lifecycle_seconds", 0),
            "ledger_sha256": file_digest(ledger_path) if ledger_path.exists() else None})
    for row in spec["cases"]:
        folder = root / f"shard_{row['shard']}" / row["key"]
        if (folder / "complete.json").exists():
            for name, sha in read(folder / "complete.json")["files"].items():
                if file_digest(folder / name) != sha:
                    raise ValueError("Prediction changed after per-video completion")
                frozen[str((folder / name).relative_to(root))] = sha
            dense, l1 = read(folder / "dense.json"), read(folder / "l1.json")
            predictions[row["key"]] = validate_dense(dense, row["duration"], row["grid_seconds"])
            details[row["key"]] = {"status": "complete", "windows": len(l1),
                "all_unknown_windows": sum(x["score"] is None for x in l1),
                "unknown_dimensions": {d: sum(x["dimensions"][d]["score"] is None for x in l1)
                                       for d in l1[0]["dimensions"]},
                "unique_dense_scores": len(set(predictions[row["key"]]))}
        else:
            predictions[row["key"]] = None
            details[row["key"]] = {"status": "failed_or_unattempted", "metrics_policy": "zero-credit full denominator"}
    write_json(root / "prediction_freeze.json", {"files": frozen, "cases": details,
        "exits_sha256": file_digest(root / "all_workers_exited.json"), "labels_not_yet_read": True})
    # Annotation values are opened only after the complete prediction manifest above.
    sys.path.insert(0, binding["qv_official_source"])
    from standalone_eval import eval as qv
    if Path(qv.__file__).resolve() != Path(binding["qv_official_source"]) / "standalone_eval/eval.py":
        raise ValueError("Wrong native QV evaluator")
    labels = {str(r["qid"]): r for r in
              (json.loads(line) for line in Path(binding["qv_labels"]).read_text().splitlines())}
    old_mr = read(binding["mr_control"])
    loader = importlib.util.spec_from_file_location("highlightjev_mr_native", Path(binding["mr_helpers"]) / "native_metrics_frozen.py")
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    helpers = module._official_helpers()
    helpers["torch"].set_num_threads(2)
    import h5py

    metrics = {"qv": {}, "mrhisum": {}}
    with h5py.File(binding["mr_labels"], "r") as mr:
        for row in spec["cases"]:
            scores = predictions[row["key"]]
            if row["dataset"] == "qv":
                label = labels[str(row["qid"])]
                if label["vid"] != row["vid"] or label["query"] != row["query"] or label["duration"] != row["duration"]:
                    raise ValueError("QV identity mismatch")
                truth = qv.mk_gt_scores(label) >= 4
                old = read(Path(binding["qv_reze"]) / "records" / f"{row['qid']}.json")["prediction"]["pred_saliency_scores"]
                item = {}
                for arm, values in (("L1_4B", scores), ("REZE_8B", old)):
                    if values is None:
                        item[arm] = {"VeryGood_mAP": 0.0, "VeryGood_Hit1": 0.0}
                        continue
                    if len(values) != len(truth) or not np.isfinite(values).all():
                        raise ValueError("Refuse native evaluator silent padding/truncation")
                    ap = [qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(values)))[2] for j in range(3)]
                    item[arm] = {"VeryGood_mAP": 100 * float(np.mean(ap)),
                                 "VeryGood_Hit1": 100 * float(truth[int(np.argmax(values))].max())}
            else:
                group = mr[row["vid"]]
                gt, cps, summary = (np.asarray(group[k][:]) for k in ("gtscore", "change_points", "gt_summary"))
                if gt.shape != (int(row["duration"]),) or summary.shape != gt.shape:
                    raise ValueError("Mr.HiSum time domain mismatch")
                item = {}
                for arm, values in (("L1_4B", scores), ("REZE_8B", old_mr["REZE_8B"][row["vid"]]["scores_1s"]),
                                    ("Constant", [0.5] * len(gt))):
                    if values is None:
                        item[arm] = {"mAP50": 0.0, "mAP15": 0.0, "F1": 0.0}
                        continue
                    if len(values) != len(gt) or not np.isfinite(values).all():
                        raise ValueError("Mr.HiSum prediction coverage mismatch")
                    hd = helpers["hd_metrics"](values, gt)
                    s = helpers["summary_metric"](values, cps, summary)
                    item[arm] = {"mAP50": float(hd["AP50"]), "mAP15": float(hd["AP15"]), "F1": float(s["F1"])}
            metrics[row["dataset"]][row["key"]] = item
    aggregates, paired = {}, {}
    for dataset, per_case in metrics.items():
        example = next(iter(per_case.values()))
        aggregates[dataset] = {arm: {m: float(np.mean([x[arm][m] for x in per_case.values()]))
                                    for m in value} for arm, value in example.items()}
        paired[dataset] = {m: paired_interval([x["L1_4B"][m] - x["REZE_8B"][m] for x in per_case.values()])
                           for m in example["L1_4B"]}
    result = {"units": "percent", "scope": "fixed QV20 train development + Mr.HiSum10 previously viewed test subset",
        "summary": aggregates, "per_case": metrics, "paired_L1_minus_REZE": paired, "diagnostics": details,
        "costs": costs, "completed": sum(x["status"] == "complete" for x in details.values()),
        "denominator": 30, "labels_read_after_prediction_freeze": True,
        "comparison_limit": "historical matched IDs; different models, sampling and scoring. Not a single-variable memory ablation.",
        "summary_score_units": "L1 0..5 (unknown -1) versus REZE 0..1; native summary knapsack uses each arm's raw scale",
        "grounding_measured": False, "L2_L3_run": False}
    write_json(root / "results.json", result)
    print(json.dumps({"summary": aggregates, "completed": result["completed"], "costs": costs}, indent=2), flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    evaluate(parser.parse_args().root)
