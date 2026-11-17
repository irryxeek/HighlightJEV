"""Post-worker CPU fusion/evaluation for the full original ordinal-QA timelines."""

import csv
import json
import os
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import DIMENSIONS, Interval, ScoredInterval, dense_export, file_digest, write_json
from .evaluate_l1 import validate_dense
from .full_eval import paired_cluster_interval
from .process_guard import worker_is_alive
from .query_transfer_analysis import checked_runtime, official_case_metrics
from .qv_tail_repair import annotation_grid
from .tg_full import verify_prior
from .tg_svh_context import weight_decision


def evaluate(root):
    from .qa_weighted_full import (
        ARCHIVE,
        ARMS,
        PRIMARY,
        REFERENCE,
        REPORT,
        WEIGHT_REFERENCE,
        questions,
        verify,
        window_scores,
    )

    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU evaluation only after worker exit")
    if (root / "results.json").exists():
        raise ValueError("Preserve completed evaluation")
    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if any(worker_is_alive(root, e) for e in exits["exits"].values()):
        raise ValueError("Model worker still active")
    verify_prior(root)
    predictions, weights, missing, frozen, local_unknown = {}, {}, [], {}, {}
    equal = {"weights": dict.fromkeys(DIMENSIONS, 0.2), "fallback": True}
    for index, row in enumerate(spec["cases"], 1):
        key, folder = row["key"], root / "cases" / row["key"]
        decision = equal
        available = (folder / "complete.json").exists()
        if available:
            done = read(folder / "complete.json")
            for name, sha in done["files"].items():
                if file_digest(folder / name) != sha:
                    raise ValueError("Weight output changed before evaluation")
                frozen[str(folder / name)] = sha
            frozen[str(folder / "complete.json")] = file_digest(folder / "complete.json")
            answer = read(folder / "weights.json")
            decision = weight_decision(answer["option_probabilities"])
            if answer["questions"] != questions(row) or any(answer[k] != v for k, v in decision.items()):
                raise ValueError("Weight conversion or request mismatch")
            weights[key] = decision
        else:
            missing.append(key)
        l1 = read(Path(row["qa_source"]) / "l1.json")
        items = {arm: [] for arm in ARMS if arm != "TG_single"}
        all_unknown, no_known_mass = 0, 0
        for window in l1:
            scores = window_scores(window, decision)
            all_unknown += scores["QA5_max"] is None
            no_known_mass += scores[PRIMARY] is None and scores["QA5_max"] is not None
            for arm in items:
                items[arm].append(
                    ScoredInterval(
                        Interval(**window["interval"]),
                        {"aggregate": {"score": scores[arm]}},
                        window["status"],
                    )
                )
        curves, exports = {}, {}
        for arm, values in items.items():
            cells = dense_export(values, row["duration"], row["grid_seconds"])
            if arm == "QA5_max" and cells != read(Path(row["qa_source"]) / "dense.json"):
                raise ValueError("Original max dense curve did not reproduce")
            if row["duration"] != row["annotation_duration"]:
                cells = annotation_grid(cells, row["annotation_duration"], row["duration"])
                if arm == "QA5_max" and cells != read(Path(row["qa_source"]) / "dense_annotation.json"):
                    raise ValueError("Original repaired QV curve did not reproduce")
            exports[arm] = cells
            curves[arm] = validate_dense(cells, row["annotation_duration"], row["grid_seconds"])
        curves["TG_single"] = validate_dense(
            read(Path(row["single_tg_source"]) / "dense.json"),
            row["annotation_duration"],
            row["grid_seconds"],
        )
        if available and decision["fallback"] and curves[PRIMARY] != curves["QA5_mean"]:
            raise ValueError("Unknown global weights must exactly preserve mean/ties")
        if not available:
            curves[PRIMARY] = None
        else:
            write_json(
                folder / "weighted_prediction.json",
                {
                    "scores": curves[PRIMARY],
                    "dense": exports[PRIMARY],
                    "source_windows": len(l1),
                    "source_l1_sha256": file_digest(Path(row["qa_source"]) / "l1.json"),
                    "weights_sha256": file_digest(folder / "weights.json"),
                    "new_local_QA_calls": 0,
                },
            )
            frozen[str(folder / "weighted_prediction.json")] = file_digest(
                folder / "weighted_prediction.json"
            )
        predictions[key] = curves
        local_unknown[key] = {
            "windows": len(l1),
            "all_dimensions_unknown": all_unknown,
            "known_local_values_but_zero_weight_mass": no_known_mass,
        }
        if index % 250 == 0:
            print(f"Fused {index}/{len(spec['cases'])}", flush=True)
    write_json(root / "frozen_curves.json", predictions)
    frozen[str(root / "frozen_curves.json")] = file_digest(root / "frozen_curves.json")
    write_json(
        root / "prediction_freeze.json",
        {
            "files": frozen,
            "missing": missing,
            "full_denominators": {"qv": 1550, "mrhisum": 1888},
            "new_labels_accessed": False,
        },
    )

    binding, qv, helpers, h5py, _ = checked_runtime(root)
    qv_labels = {
        str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())
    }
    original = read(REFERENCE / "results.json")
    per_case = {}
    with h5py.File(binding["mr_labels"], "r") as mr_labels:
        for row in spec["cases"]:
            key = row["key"]
            per_case[key] = official_case_metrics(row, predictions[key], qv_labels, mr_labels, qv, helpers)
            for arm in ("QA5_max", "TG_single"):
                if any(
                    abs(value - original["per_case"][key][arm][m]) > 1e-8
                    for m, value in per_case[key][arm].items()
                ):
                    raise ValueError("Original full-set metric did not reproduce: " + key)

    summary, paired, weight_summary = {}, {}, {}
    for dataset in ("qv", "mrhisum"):
        rows = [r for r in spec["cases"] if r["dataset"] == dataset]
        metrics = list(per_case[rows[0]["key"]][PRIMARY])
        summary[dataset] = {
            a: {m: float(np.mean([per_case[r["key"]][a][m] for r in rows])) for m in metrics} for a in ARMS
        }
        paired[dataset] = {
            a: {
                m: paired_cluster_interval(
                    [per_case[r["key"]][PRIMARY][m] - per_case[r["key"]][a][m] for r in rows],
                    [r["source_video"] for r in rows],
                )
                for m in metrics
            }
            for a in ARMS
            if a != PRIMARY
        }
        valid = [r for r in rows if r["key"] in weights]
        weight_summary[dataset] = {
            "n": len(rows),
            "weight_complete": len(valid),
            "fallback": sum(weights[r["key"]]["fallback"] for r in valid),
            "same_curve_as_mean": sum(
                predictions[r["key"]][PRIMARY] == predictions[r["key"]]["QA5_mean"] for r in valid
            ),
            "mean_weights": {
                d: float(np.mean([weights[r["key"]]["weights"][d] for r in valid])) if valid else None
                for d in DIMENSIONS
            },
        }

    ledgers, counts, token_count, ids = {}, Counter(), 0, set()
    for path in root.glob("shard_*/requests.jsonl"):
        ledgers[str(path)] = file_digest(path)
        for row in map(json.loads, path.read_text().splitlines()):
            counts[row["status"]] += 1
            if row["status"] == "started":
                if row["question"]["id"] in ids:
                    raise ValueError("Duplicate attempted query violates zero retry")
                ids.add(row["question"]["id"])
                token_count += row["input_tokens"]
    if counts["started"] > spec["max_attempts"] or token_count > spec["max_logical_input_tokens"]:
        raise ValueError("Full weight run exceeded request/token budget")
    if not missing and (counts["started"] != 16990 or counts["complete"] != 16990 or counts["failed"]):
        raise ValueError("Complete full scope must account for all unique new weight calls")
    verify_prior(root)
    if helpers["torch"].cuda.is_initialized():
        raise ValueError("CPU evaluation initialized CUDA")
    cost = {
        "attempts": counts["started"],
        "successes": counts["complete"],
        "failed": counts["failed"],
        "unresolved_started": counts["started"] - counts["complete"] - counts["failed"],
        "logical_input_tokens": token_count,
        "generated_tokens": 0,
        "gpu_seconds": exits["gpu_seconds"],
        "worker_starts": exits["worker_starts"],
        "retries": 0,
        "ledger_sha256": ledgers,
        "new_local_QA_calls": 0,
        "new_TG_calls": 0,
    }
    result = {
        "status": "complete" if not missing else "partial",
        "completed": 3438 - len(missing),
        "total": 3438,
        "reused_weights": 40,
        "scope": original["scope"],
        "units": "percent",
        "summary": summary,
        "paired": paired,
        "weight_summary": weight_summary,
        "per_case": per_case,
        "local_unknown": local_unknown,
        "missing": missing,
        "cost": cost,
        "old_weight_cost_separate": read(WEIGHT_REFERENCE / "results.json")["cost"],
        "original_QA_TG_exactly_reproduced": True,
        "old_sources_unchanged": True,
        "limitation": "Previously viewed validation/available test set; global importance not local reliability; no claim of fresh/Cached equivalence.",
    }
    write_json(root / "results.json", result)
    with (root / "per_case_metrics.csv").open("w") as stream:
        writer = csv.writer(stream)
        writer.writerow(["dataset", "key", "arm", "metric", "value"])
        for row in spec["cases"]:
            for arm, metrics in per_case[row["key"]].items():
                for metric, value in metrics.items():
                    writer.writerow([row["dataset"], row["key"], arm, metric, value])
    with (root / "weights.csv").open("w") as stream:
        writer = csv.writer(stream)
        writer.writerow(["dataset", "key", "reused", "fallback", *DIMENSIONS])
        for row in spec["cases"]:
            if row["key"] in weights:
                d = weights[row["key"]]
                writer.writerow(
                    [
                        row["dataset"],
                        row["key"],
                        row["reuse_weight"],
                        d["fallback"],
                        *[d["weights"][k] for k in DIMENSIONS],
                    ]
                )
    lines = [
        "# 原五维 QA 全量上下文加权结果",
        "",
        "QV为完整val1550；Mr.HiSum为可用test1888/官方2000，112条未补齐。",
        "复用原3秒、0–5/U局部评分；仅补充3398条视频/query的全局权重，旧40条权重复用。",
        "",
        "## 指标（%）",
        "",
        "| 方法 | QV mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for arm in ARMS:
        q, m = summary["qv"][arm], summary["mrhisum"][arm]
        lines.append(
            f"| {arm} | {q['VeryGood_mAP']:.4f} | {q['VeryGood_Hit1']:.4f} | {m['mAP50']:.4f} | {m['mAP15']:.4f} | {m['F1']:.4f} |"
        )
    lines += [
        "",
        "## 加权相对对照的配对差（百分点）",
        "",
        "| 数据集/指标 | 对照 | 差值 | 95%区间 | 升/降/平 |",
        "|---|---|---:|---|---|",
    ]
    for dataset, controls in paired.items():
        for arm, metrics in controls.items():
            for metric, item in metrics.items():
                lo, hi = item["bootstrap_95ci_pp"]
                lines.append(
                    f"| {dataset}/{metric} | {arm} | {item['mean_pp']:+.4f} | [{lo:+.4f}, {hi:+.4f}] | {item['improved']}/{item['worse']}/{item['unchanged']} |"
                )
    lines += [
        "",
        "QV按原始视频源聚类，Mr按视频，seed42、10000次bootstrap；区间跨0时不声称稳定改善。",
        "摘要F1保留原KTS/15%选片器，受评分分布影响；不能仅凭F1差异判定价值理解收益。",
        "",
        "## 权重与未知",
        "",
        "```json",
        json.dumps(weight_summary, ensure_ascii=False, indent=2),
        "```",
        "",
        "视频级重要性任一U或全零时精确回退等权；局部U不当作0，排除该维后重归一化；全U保留-1导出。",
        "发生技术失败的样本保留完整分母，加权新条件记0指标，不用旧结果冒充新的判断。",
        "",
        "## 成本与核验",
        "",
        "```json",
        json.dumps(cost, ensure_ascii=False, indent=2),
        "```",
        "",
        f"完成 {3438 - len(missing)}/3438，缺失 {len(missing)}；旧QA/max及TG逐例指标精确复现，旧文件哈希保持不变。",
        "所有权重与曲线在读标签前冻结；没有用测试标签拟合权重，没有新增局部QA、TG、音频、回看或L2/L3。",
        "旧40条权重的200次调用、3427910逻辑token、211.719762秒GPU生命周期另计，未转移旧额度。",
        "",
        f"完整运行目录：`{root}`。归档包含原概率、权重、账本、源码冻结、逐例指标与退出收据。",
        "",
    ]
    text = "\n".join(lines)
    (root / "REPORT.md").write_text(text)
    REPORT.write_text(text)
    write_json(
        root / "complete.json",
        {
            "status": result["status"],
            "completed": result["completed"],
            "results_sha256": file_digest(root / "results.json"),
            "report_sha256": file_digest(root / "REPORT.md"),
            "old_outputs_unchanged": True,
            "new_local_QA_calls": 0,
            "new_TG_calls": 0,
        },
    )
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for name in (
        "results.json",
        "REPORT.md",
        "per_case_metrics.csv",
        "weights.csv",
        "scope.json",
        "PROTOCOL.md",
        "cpu_review.json",
        "cpu_contracts.json",
        "preparation.json",
        "prediction_freeze.json",
        "prior_predictions.json",
        "complete.json",
        "all_workers_exited.json",
    ):
        shutil.copy2(root / name, ARCHIVE / name)
    # Full raw traces stay in the durable run; repository archive records their hashes and location.
    write_json(
        ARCHIVE / "trace_manifest.json",
        {
            "run_root": str(root),
            "weight_and_curve_files": frozen,
            "request_ledgers": ledgers,
            "source_snapshot": read(root / "preparation.json")["sources"],
        },
    )
    print(
        json.dumps({"completed": result["completed"], "summary": summary, "cost": cost}, indent=2), flush=True
    )
