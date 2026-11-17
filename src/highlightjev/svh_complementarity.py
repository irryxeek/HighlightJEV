"""CPU-only, matched-time-budget complementarity of existing SVH35 predictions."""

import csv
import importlib.util
import math
import os
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import DIMENSIONS, file_digest, write_json
from .tg_full import verify_prior
from .tg_svhighlights import project_svh

BUDGET = 0.10


def budget_allocation(scores, durations, fraction=BUDGET):
    """Exact duration budget, descending scores, chronological stable ties.

    An allocation is seconds selected within a constant-label/score evaluation cell.
    Fractional cutoff cells select their beginning; no labels enter this operation.
    """
    if len(scores) != len(durations) or not len(scores) or not 0 < fraction <= 1:
        raise ValueError("Invalid score/duration grid or budget")
    if not all(math.isfinite(float(x)) for x in scores) or not all(
        math.isfinite(float(d)) and d > 0 for d in durations
    ):
        raise ValueError("Finite scores and positive durations required")
    remaining = sum(durations) * fraction
    selected = np.zeros(len(scores), dtype=float)
    order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))
    for i in order:
        take = min(durations[i], remaining)
        selected[i] = take
        remaining -= take
        if remaining < 1e-9:
            break
    return selected


def overlap_stats(base, other, truth, durations):
    """Duration-weighted partition; union has its actual, potentially larger budget."""
    b, v, y, dt = (np.asarray(x, dtype=float) for x in (base, other, truth, durations))
    if not (b.shape == v.shape == y.shape == dt.shape) or not np.isin(y, [0, 1]).all():
        raise ValueError("Require matched binary SVHighlights labels")
    if np.any(b < 0) or np.any(v < 0) or np.any(b > dt) or np.any(v > dt):
        raise ValueError("Allocation exceeds time cells")
    both, union = np.minimum(b, v), np.maximum(b, v)
    total_positive = float(dt @ y)
    if total_positive <= 0:
        raise ValueError("Positive-duration recall undefined")
    result = {
        "video_seconds": float(dt.sum()),
        "positive_seconds": total_positive,
        "base_selected_seconds": float(b.sum()),
        "value_selected_seconds": float(v.sum()),
        "both_hit_seconds": float(both @ y),
        "base_only_hit_seconds": float((b - both) @ y),
        "value_only_hit_seconds": float((v - both) @ y),
        "neither_hit_seconds": float((dt - union) @ y),
        "value_only_unlabeled_seconds": float((v - both) @ (1 - y)),
        "base_only_unlabeled_seconds": float((b - both) @ (1 - y)),
        "union_selected_seconds": float(union.sum()),
        "union_unlabeled_seconds": float(union @ (1 - y)),
        "base_recall_pct": float(b @ y / total_positive * 100),
        "value_recall_pct": float(v @ y / total_positive * 100),
        "union_recall_pct": float(union @ y / total_positive * 100),
        "value_precision_pct": float(v @ y / v.sum() * 100),
    }
    result["recall_change_pp"] = result["value_recall_pct"] - result["base_recall_pct"]
    return result


def run(root, reference):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only diagnostic required")
    # The future seven identities/queries are already frozen before labels are read.
    spec = read(root / "scope.json")
    out = root / "complementarity35"
    out.mkdir(exist_ok=False)
    verify_prior(root)
    previous = read(reference / "scope.json")
    sport, original = Path(previous["reference_root"]), Path(previous["original_root"])
    binding = read(root / "evaluation_binding.json")
    if file_digest(binding["labels_path_for_separate_evaluation"]) != binding["labels_sha256"]:
        raise ValueError("Label source changed")
    write_json(
        out / "protocol.json",
        {
            "budget_fraction": BUDGET,
            "selection": "Per-video exact 10% floor-second duration, descending score, chronological ties",
            "cutoff": "Fractional final evaluation cell; no label-dependent selection",
            "scope": [r["key"] for r in previous["cases"]],
            "new_query_manifest_sha256_before_labels": file_digest(root / "prompt_manifest.json"),
            "seven_case_scope_sha256_before_labels": file_digest(root / "scope.json"),
            "union_is_larger_budget_not_a_new_method": True,
            "GT_used_for_descriptive_error_partition_only": True,
            "new_model_calls": 0,
        },
    )
    labels = {
        r["vid"]: r["saliency_scores"] for r in read(Path(binding["labels_path_for_separate_evaluation"]))
    }
    module = importlib.util.spec_from_file_location(
        "svh_frozen_complementarity", root / "svhighlights_eval.py"
    )
    official = importlib.util.module_from_spec(module)
    module.loader.exec_module(official)
    all_cases, rows_out = {}, []
    for row in previous["cases"]:
        key = row["key"]
        stored = read(sport / "cases" / key / "dense.json")
        old = read(original / "cases" / key / "dense.json")
        pred = read(sport / "cases" / key / "prediction.json")
        dense = {"TG_single": old["TG_single"], **{a: stored[a] for a in ("TG5_sport_mean", "TG5_sport_max")}}
        dense["TG5_context_weighted"] = read(reference / "cases" / key / "weighted_prediction.json")["dense"]
        for d in DIMENSIONS:
            dense[d] = project_svh(
                pred["dimension_probabilities"][d], pred["bounds"], row["duration"], row["n_clips"]
            )
        dt = np.array([c["end"] - c["start"] for c in dense["TG_single"]])
        y = np.array(labels[row["vid"]])
        if len(y) != row["n_clips"] or abs(dt.sum() - int(row["duration"])) > 1e-8:
            raise ValueError("Registered label/time grid differs")
        scores = {a: [c["score"] for c in cells] for a, cells in dense.items()}
        allocations = {a: budget_allocation(s, dt) for a, s in scores.items()}
        aps = {a: float(official.get_ap(y, s) * 100) for a, s in scores.items()}
        old_results = read(reference / "results.json")["per_case"][key]
        for a in ("TG_single", "TG5_sport_mean", "TG5_sport_max", "TG5_context_weighted"):
            if abs(round(aps[a], 2) - old_results[a]["HL-mAP"]) > 1e-7:
                raise ValueError("Old AP did not reproduce")
        comparisons = {}
        for a in dense:
            if a == "TG_single":
                continue
            stats = overlap_stats(allocations["TG_single"], allocations[a], y, dt)
            stats["AP"] = aps[a]
            stats["base_AP"] = aps["TG_single"]
            comparisons[a] = stats
            rows_out.append({"key": key, "sport": row["sport"], "arm": a, **stats})
        all_cases[key] = {"sport": row["sport"], "comparisons": comparisons}
        write_json(
            out / f"{key}.json",
            {
                **all_cases[key],
                "selection_seconds_per_eval_cell": {a: v.tolist() for a, v in allocations.items()},
                "all_scores_and_labels_are_existing": True,
            },
        )
    arms = list(next(iter(all_cases.values()))["comparisons"])
    summary = {}
    for arm in arms:
        items = [v["comparisons"][arm] for v in all_cases.values()]
        totals = {k: sum(v[k] for v in items) for k in items[0] if k.endswith("seconds")}
        summary[arm] = {
            "totals": totals,
            "mean_video": {
                k: float(np.mean([v[k] for v in items])) for k in items[0] if not k.endswith("seconds")
            },
            "videos_with_value_only_hits": sum(v["value_only_hit_seconds"] > 1e-7 for v in items),
            "videos_with_net_recall_gain": sum(v["recall_change_pp"] > 1e-7 for v in items),
            "pooled_precision_of_added_time_pct": 100
            * totals["value_only_hit_seconds"]
            / (totals["value_only_hit_seconds"] + totals["value_only_unlabeled_seconds"]),
            "actual_union_video_fraction": totals["union_selected_seconds"] / totals["video_seconds"],
        }
    result = {
        "completed": 35,
        "budget_fraction": BUDGET,
        "summary": summary,
        "per_case": all_cases,
        "new_model_calls": 0,
        "new_gpu_seconds": 0,
        "future_queries_changed_by_diagnosis": False,
        "future_scope_sha256": file_digest(root / "scope.json"),
        "version": spec["version"],
    }
    write_json(out / "analysis.json", result)
    with (out / "per_video.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows_out[0]))
        writer.writeheader()
        writer.writerows(rows_out)
    lines = [
        "# SVHighlights35：等时长候选互补性诊断",
        "",
        "每条曲线独立选取10%视频时长；以下召回按标注正例秒数计算，先逐视频再平均。",
        "",
        "| 曲线 | 原mAP | 自身召回% | 相对单query召回pp | 独有命中场数 | 新增时长标注精度% | 并集实际预算% |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for a, s in summary.items():
        m = s["mean_video"]
        lines.append(
            f"| {a} | {m['AP']:.2f} | {m['value_recall_pct']:.2f} | {m['recall_change_pp']:+.2f} | {s['videos_with_value_only_hits']}/35 | {s['pooled_precision_of_added_time_pct']:.2f} | {s['actual_union_video_fraction'] * 100:.2f} |"
        )
    lines += [
        "",
        f"单query的10%预算平均召回：{summary[arms[0]]['mean_video']['base_recall_pct']:.2f}%。",
        "",
        "互补不等于净增益：同时报告价值独有命中、单query独有命中和未标注时长。并集通常超过10%，仅作信息互补描述，不能宣称等预算新方法改善。",
        "连续正例秒数不等于独立事件；未标注也不意味着没有观看价值。时间格尾部按真实1秒长度处理，分数同分按时间先后决定，最终格允许部分时长。",
        "所有35场保留；没有根据本轮指标选择七场或修改新提示。旧AP全部复现。未重新识别视觉内容；广告、转场等解释仅引用已有图板，不能由标签自动赋予语义类别。",
        "本分析没有新增模型推理或GPU使用。",
    ]
    (out / "REPORT.md").write_text("\n".join(lines) + "\n")
    verify_prior(root)
    write_json(
        out / "complete.json",
        {
            "completed": 35,
            "new_model_calls": 0,
            "files": {p.name: file_digest(p) for p in out.iterdir() if p.is_file()},
        },
    )
    print({"complementarity_completed": 35, "new_model_calls": 0}, flush=True)
