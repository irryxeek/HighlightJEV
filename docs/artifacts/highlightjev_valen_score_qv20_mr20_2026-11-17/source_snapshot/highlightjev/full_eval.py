"""Post-exit CPU native metrics for all frozen QV1550 / available Mr.HiSum1888 cases."""

import argparse
import importlib.util
import json
import os
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import file_digest, write_json
from .evaluate_l1 import validate_dense
from .process_guard import worker_is_alive


def paired_cluster_interval(values, groups):
    if not values or len(values) != len(groups) or not np.isfinite(values).all():
        raise ValueError("Expected complete finite paired values and source-video groups")
    unique = sorted(set(groups))
    sums = np.array([sum(v for v, g in zip(values, groups, strict=True) if g == key) for key in unique])
    counts = np.array([groups.count(key) for key in unique])
    rng, means = np.random.default_rng(42), []
    for _ in range(10):
        indices = rng.integers(0, len(unique), size=(1000, len(unique)))
        means.extend((sums[indices].sum(1) / counts[indices].sum(1)).tolist())
    return {"mean_pp": float(np.mean(values)), "bootstrap_95ci_pp": np.quantile(means, [0.025, 0.975]).tolist(),
        "n_cases": len(values), "n_source_videos": len(unique), "seed": 42, "resamples": 10000,
        "resampling_unit": "source_video", "improved": sum(v > 1e-9 for v in values),
        "worse": sum(v < -1e-9 for v in values), "unchanged": sum(abs(v) <= 1e-9 for v in values)}


def summarize(per_case, rows):
    if set(per_case) != {r["key"] for r in rows}:
        raise ValueError("Evaluation cannot remove failures or unattempted cases")
    example = next(iter(per_case.values()))
    metrics = {arm: {m: float(np.mean([per_case[r["key"]][arm][m] for r in rows])) for m in score}
               for arm, score in example.items()}
    paired = {m: paired_cluster_interval([per_case[r["key"]]["L1_4B"][m]
        - per_case[r["key"]]["REZE_8B"][m] for r in rows], [r["source_video"] for r in rows])
        for m in example["L1_4B"]}
    return {"n": len(rows), "metrics": metrics, "paired_L1_minus_REZE": paired}


def evaluate(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Evaluate on CPU after all GPU workers exit")
    spec, binding, exits = (read(root / name) for name in ("scope.json", "evaluation_binding.json", "all_workers_exited.json"))
    if exits["status"] != "complete" or any(worker_is_alive(root, r) for r in exits["exits"].values()):
        raise ValueError("Refuse premature evaluation")
    rows = spec["cases"]
    if Counter(r["dataset"] for r in rows) != {"qv": 1550, "mrhisum": 1888}:
        raise ValueError("Expected the full frozen available scope")
    for name, sha in binding["files_sha256"].items():
        if file_digest(name) != sha:
            raise ValueError("Native evaluation binding changed: " + name)
    if file_digest(binding["mr_labels"]) != binding["mr_labels_sha256"]:
        raise ValueError("Native Mr.HiSum labels changed")
    predictions, frozen, cache_checks, details = {}, {}, {}, {}
    for row in rows:
        folder = root / "cases" / row["key"]
        receipt = folder / "complete.json"
        if not receipt.exists():
            if not (folder / "failure.json").exists():
                raise ValueError("Missing case without a declared failure")
            predictions[row["key"]] = None
            details[row["key"]] = {"status": "input_failure", "policy": "zero_credit", "reused": False}
            frozen[str((folder / "failure.json").relative_to(root))] = file_digest(folder / "failure.json")
            continue
        for name, sha in read(receipt)["files"].items():
            if file_digest(folder / name) != sha:
                raise ValueError("Completed prediction changed")
            frozen[str((folder / name).relative_to(root))] = sha
        predictions[row["key"]] = validate_dense(read(folder / "dense.json"), row["duration"], row["grid_seconds"])
        cache_checks[row["key"]] = read(folder / "cache_validation.json")
        if row["reuse"]:
            cache_checks[row["key"]].update(read(root / "reused_cache_diagnostics.json")[row["key"]])
        details[row["key"]] = {"status": "complete", "reused": bool(row["reuse"]),
            "all_unknown_windows": read(receipt)["all_unknown_windows"]}
    write_json(root / "prediction_freeze.json", {"files": frozen, "cases": details,
        "labels_not_yet_read": True, "exits_sha256": file_digest(root / "all_workers_exited.json")})
    sys.path.insert(0, binding["qv_official_source"])
    from standalone_eval import eval as qv
    if Path(qv.__file__).resolve() != Path(binding["qv_official_source"]) / "standalone_eval/eval.py":
        raise ValueError("Wrong QV evaluator imported")
    labels = {str(r["qid"]): r for r in (json.loads(line) for line in Path(binding["qv_labels"]).read_text().splitlines())}
    loader = importlib.util.spec_from_file_location("highlightjev_full_mr_native", Path(binding["mr_helpers"]) / "native_metrics_frozen.py")
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    helpers = module._official_helpers()
    helpers["torch"].set_num_threads(2)
    import h5py

    metrics = {"qv": {}, "mrhisum": {}}
    with h5py.File(binding["mr_labels"], "r") as mr:
        for row in rows:
            key, ds = row["key"], row["dataset"]
            scores = predictions[key]
            old = read(row["historical_prediction"])
            item = {}
            if ds == "qv":
                label = labels[str(row["qid"])]
                if any(label[k] != row[k] for k in ("vid", "query", "duration")):
                    raise ValueError("QV identity mismatch")
                truth = qv.mk_gt_scores(label) >= 4
                for arm, values in (("L1_4B", scores), ("REZE_8B", old["prediction"]["pred_saliency_scores"])):
                    if values is None:
                        item[arm] = {"VeryGood_mAP": 0.0, "VeryGood_Hit1": 0.0}
                        continue
                    if len(values) != len(truth) or not np.isfinite(values).all():
                        raise ValueError("Incomplete/nonfinite QV grid")
                    ap = [qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(values)))[2] for j in range(3)]
                    item[arm] = {"VeryGood_mAP": 100 * float(np.mean(ap)),
                                 "VeryGood_Hit1": 100 * float(truth[int(np.argmax(values))].max())}
            else:
                group = mr[row["vid"]]
                gt, cps, summary = (np.asarray(group[k][:]) for k in ("gtscore", "change_points", "gt_summary"))
                if gt.shape != (row["duration"],) or summary.shape != gt.shape:
                    raise ValueError("Mr.HiSum native time domain mismatch")
                if old["vid"] != row["vid"]:
                    raise ValueError("Mr.HiSum historical identity mismatch")
                for arm, values in (("L1_4B", scores), ("REZE_8B", old["second_scores"]), ("Constant", [0.5] * len(gt))):
                    if values is None:
                        item[arm] = {"mAP50": 0.0, "mAP15": 0.0, "F1": 0.0}
                        continue
                    if len(values) != len(gt) or not np.isfinite(values).all():
                        raise ValueError("Incomplete/nonfinite Mr.HiSum grid")
                    hd, sm = helpers["hd_metrics"](values, gt), helpers["summary_metric"](values, cps, summary)
                    item[arm] = {"mAP50": float(hd["AP50"]), "mAP15": float(hd["AP15"]), "F1": float(sm["F1"])}
            metrics[ds][key] = item
    aggregates = {ds: summarize(data, [r for r in rows if r["dataset"] == ds]) for ds, data in metrics.items()}
    newly_run = [r for r in rows if r["dataset"] == "mrhisum" and not r["reuse"]]
    aggregates["mrhisum_new1878"] = summarize({r["key"]: metrics["mrhisum"][r["key"]] for r in newly_run}, newly_run)
    costs = []
    for i in range(4):
        path = root / f"shard_{i}/requests.jsonl"
        counts, tokens = Counter(), 0
        with path.open() as stream:
            for line in stream:
                r = json.loads(line)
                counts[r["status"]] += 1
                if r["status"] == "started":
                    tokens += r["input_tokens"]
        complete = read(root / f"shard_{i}/complete.json")
        if (counts["started"] != counts["complete"] or counts["started"] != complete["attempts"]
                or tokens != complete["logical_input_tokens"] or file_digest(path) != complete["ledger_sha256"]):
            raise ValueError("Full-run request accounting mismatch")
        costs.append({"shard": i, "attempts": counts["started"], "successes": counts["complete"],
            "logical_input_tokens": tokens, "ledger_sha256": complete["ledger_sha256"],
            "gpu_seconds": exits["exits"][str(i)]["worker_lifecycle_seconds"]})
    cross_path = {"reference_pairs": len(cache_checks),
        "max_repeat_abs_error": max(c["repeat_max_abs_error"] for c in cache_checks.values()),
        "max_fresh_abs_error": max(c["fresh_max_abs_error"] for c in cache_checks.values()),
        "fresh_over_0_01": [k for k, c in cache_checks.items() if c["fresh_max_abs_error"] > 0.01],
        "fresh_unknown_flip": [k for k, c in cache_checks.items() if c.get("fresh_unknown_flip", False)],
        "reused_pilot_flip_count": sum(cache_checks[r["key"]]["fresh_unknown_flip"] for r in rows if r["reuse"]),
        "all_question_cross_path_equivalence": False}
    result = {"scope": spec["evaluation_scope"], "units": "percent", "summary": aggregates,
        "per_case": metrics, "case_status": details, "new_costs": costs, "reused_cases": 10,
        "reused_successes": 3095, "reused_source": spec["pilot_run"], "cache_diagnostics": cross_path,
        "completed": sum(v["status"] == "complete" for v in details.values()),
        "input_failures": [k for k, v in details.items() if v["status"] != "complete"],
        "official_mr_2000_model_inference_complete": False, "grounding_measured": False,
        "coverage_adjusted_Mr_lower_bound_not_official_full_result": {
            m: value * 1888 / 2000 for m, value in aggregates["mrhisum"]["metrics"]["L1_4B"].items()},
        "historical_REZE_limit": "Same IDs and native evaluator; different model/sampling/scoring, not a single-variable comparison"}
    write_json(root / "results.json", result)
    table = ["# 原 L1 官方 Cached 全量可用集结果", "", "只运行原 L1；M2/M4、L2/L3 未运行。",
        "QV 为完整验证集 1,550 查询；Mr.HiSum 为可用测试集 1,888/2,000，缺失名单独立保留。", "",
        "| 范围／指标 | L1-4B | 历史 REZE-8B |", "|---|---:|---:|"]
    for ds in ("qv", "mrhisum", "mrhisum_new1878"):
        summary = aggregates[ds]["metrics"]
        for metric, value in summary["L1_4B"].items():
            table.append(f"| {ds} / {metric} | {value:.4f} | {summary['REZE_8B'][metric]:.4f} |")
    table += ["", "配对区间、完整逐视频指标、未知和跨路径诊断见 `results.json`。QV 按源视频聚类重采样，Mr.HiSum 按完整视频重采样。",
        "历史 REZE 对照存在模型及采样差异，不能单独归因于价值维度或缓存。未缓存数值差异不代表本轮 Cached 内复问失败。",
        f"新调用 {sum(c['attempts'] for c in costs):,}，GPU 生命周期 {exits['gpu_seconds'] / 3600:.4f} GPUh；另复用旧 3,095 次成功记录，旧成本未重置。"]
    (root / "REPORT.md").write_text("\n".join(table) + "\n")
    write_json(root / "complete.json", {"status": "complete", "completed": result["completed"],
        "input_failures": result["input_failures"], "results_sha256": file_digest(root / "results.json"),
        "report_sha256": file_digest(root / "REPORT.md"), "gpu_seconds": exits["gpu_seconds"]})
    print(json.dumps({"summary": aggregates, "completed": result["completed"], "costs": costs}, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    evaluate(parser.parse_args().root)
