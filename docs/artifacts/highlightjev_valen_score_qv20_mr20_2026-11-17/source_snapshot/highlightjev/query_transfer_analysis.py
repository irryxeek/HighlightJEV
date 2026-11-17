"""CPU-only paired diagnostics for the fixed QV20 and Mr.HiSum20 query test."""

import csv
import json
import os
import shutil
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import DIMENSIONS, file_digest, write_json
from .evaluate_l1 import validate_dense
from .process_guard import worker_is_alive
from .svh_complementarity import budget_allocation, overlap_stats
from .tg_full import load_qa_scores as qv_qa_scores
from .tg_full import verify_prior
from .tg_fusion_analysis import mean_fusion
from .tg_mr_full import load_qa_scores as mr_qa_scores
from .tg_mr_full import native_metrics
from .tg_pilot import project_curve
from .tg_value_pilot import metric_runtime


def old_curves(root, row):
    spec = read(root / "scope.json")
    pred = read(Path(spec["reference_root"]) / "cases" / row["key"] / "prediction.json")
    record = read(root / "inputs" / row["key"] / "input.json")
    if pred["bounds"] != record["score_bounds"]:
        raise ValueError("Original probability timeline changed")

    def project(values):
        return [
            c["score"]
            for c in project_curve(values, pred["bounds"], row["annotation_duration"], row["grid_seconds"])
        ]

    curves = {d: project(pred["dimension_probabilities"][d]) for d in DIMENSIONS}
    curves.update(
        {
            "TG_single": validate_dense(
                read(Path(row["single_tg_source"]) / "dense.json"),
                row["annotation_duration"],
                row["grid_seconds"],
            ),
            "TG5_M2M4_max": project(pred["probabilities"]),
            "TG5_M2M4_mean": project(mean_fusion(pred["dimension_probabilities"])),
            "QA5": qv_qa_scores(row) if row["dataset"] == "qv" else mr_qa_scores(row),
        }
    )
    curves["old_kinetic"], curves["old_affect"] = curves["kinetic"], curves["affect"]
    return curves


def checked_runtime(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Explicit CPU-only evaluation required")
    for path, sha in read(root / "metric_sources.json").items():
        if file_digest(path) != sha:
            raise ValueError("Frozen evaluator changed: " + path)
    runtime = metric_runtime(root)
    binding = runtime[0]
    for ds in ("qv", "mr"):
        if file_digest(binding[ds + "_labels"]) != binding[ds + "_labels_sha256"]:
            raise ValueError("Frozen annotations changed")
    return runtime


def qv_truth(row, labels, evaluator):
    label = labels[str(row["qid"])]
    if (
        label["query"] != row["query"]
        or label["vid"] != row["vid"]
        or label["duration"] != row["annotation_duration"]
    ):
        raise ValueError("Original QV identity changed")
    return evaluator.mk_gt_scores(label) >= 4


def official_case_metrics(row, curves, qv_labels, mr_labels, qv, helpers):
    if row["dataset"] == "qv":
        truth = qv_truth(row, qv_labels, qv)
        return {
            a: {"VeryGood_mAP": 0.0, "VeryGood_Hit1": 0.0}
            if v is None
            else {
                "VeryGood_mAP": 100
                * float(
                    np.mean(
                        [qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(v)))[2] for j in range(3)]
                    )
                ),
                "VeryGood_Hit1": 100 * float(truth[int(np.argmax(v))].max()),
            }
            for a, v in curves.items()
        }
    group = mr_labels[row["vid"]]
    gt, cps, summary = (np.asarray(group[k][:]) for k in ("gtscore", "change_points", "gt_summary"))
    if gt.shape != (row["duration"],):
        raise ValueError("Original Mr.HiSum timeline changed")
    return {a: native_metrics(v, gt, cps, summary, helpers) for a, v in curves.items()}


def verify_old_metrics(root, key, metrics):
    spec = read(root / "scope.json")
    before = read(Path(spec["reference_root"]) / "results.json")["per_case"][key]
    mean = read(Path(spec["mean_reference_root"]) / "results.json")["per_case"][key]
    aliases = {"old_kinetic": "kinetic", "old_affect": "affect"}
    for arm in ("TG_single", "TG5_M2M4_max", "QA5", "old_kinetic", "old_affect"):
        target = before[aliases.get(arm, arm)]
        if any(abs(v - target[m]) > 1e-8 for m, v in metrics[arm].items()):
            raise ValueError("Old metric did not reproduce: " + key + ":" + arm)
    if any(abs(v - mean["TG5_mean"][m]) > 1e-8 for m, v in metrics["TG5_M2M4_mean"].items()):
        raise ValueError("Old mean fusion did not reproduce")


def mean_dicts(items):
    """Undefined recall stays undefined; expose the denominator separately."""
    return {
        k: float(np.mean([x[k] for x in items if x[k] is not None]))
        if any(x[k] is not None for x in items)
        else None
        for k in items[0]
    }


def comparison(base, other, labels, durations):
    """Average annotators without OR-ing them or counting absent positives as misses."""
    y = np.asarray(labels, dtype=float)
    if y.ndim == 1:
        y = y[:, None]
    dt = np.asarray(durations, dtype=float)
    if y.ndim != 2 or len(y) != len(dt) or not np.isin(y, [0, 1]).all():
        raise ValueError("Invalid binary annotation grid")
    details = []
    for j in range(y.shape[1]):
        truth = y[:, j]
        if float(dt @ truth) > 0:
            stats = overlap_stats(base, other, truth, dt)
            stats["added_positive_recall_pp"] = (
                stats["value_only_hit_seconds"] / stats["positive_seconds"] * 100
            )
            stats["lost_positive_recall_pp"] = (
                stats["base_only_hit_seconds"] / stats["positive_seconds"] * 100
            )
        else:
            # Empty-positive annotators are retained with explicit undefined recall.
            b, v = np.asarray(base), np.asarray(other)
            both, union = np.minimum(b, v), np.maximum(b, v)
            stats = {
                "video_seconds": float(dt.sum()),
                "positive_seconds": 0.0,
                "base_selected_seconds": float(b.sum()),
                "value_selected_seconds": float(v.sum()),
                "both_hit_seconds": 0.0,
                "base_only_hit_seconds": 0.0,
                "value_only_hit_seconds": 0.0,
                "neither_hit_seconds": 0.0,
                "value_only_unlabeled_seconds": float((v - both).sum()),
                "base_only_unlabeled_seconds": float((b - both).sum()),
                "union_selected_seconds": float(union.sum()),
                "union_unlabeled_seconds": float(union.sum()),
                "base_recall_pct": None,
                "value_recall_pct": None,
                "union_recall_pct": None,
                "value_precision_pct": 0.0,
                "recall_change_pp": None,
                "added_positive_recall_pp": None,
                "lost_positive_recall_pp": None,
            }
        details.append(stats)
    return {
        "mean": mean_dicts(details),
        "annotators": details,
        "positive_annotator_count": sum(d["positive_seconds"] > 0 for d in details),
        "annotator_count": len(details),
    }


def complementarity(root):
    from .tg_query_transfer import check_plan

    spec = read(root / "scope.json")
    check_plan(spec)
    verify_prior(root)
    out = root / "complementarity40"
    out.mkdir(exist_ok=False)
    write_json(
        out / "protocol.json",
        {
            "fixed_cases": [r["key"] for r in spec["cases"]],
            "fraction": 0.10,
            "prompt_manifest_sha256_before_analysis": file_digest(root / "prompt_manifest.json"),
            "scope_sha256_before_analysis": file_digest(root / "scope.json"),
            "qv": "2s native grid, three separate >=4 annotators; never OR for recall",
            "mrhisum": "official float32 5s means and original top50/top15 binary targets; actual partial tail duration",
            "selection": "exact time budget, score-descending and chronological ties; fractional final cell",
            "empty_positive_policy": "undefined recall retained and counted, not replaced with zero",
            "union_is_larger_budget": True,
            "GT_changes_queries_or_selection": False,
            "new_model_calls": 0,
            "new_tokens": 0,
            "gpu_seconds": 0,
        },
    )
    predictions = {r["key"]: old_curves(root, r) for r in spec["cases"]}
    binding, qv, helpers, h5py, _ = checked_runtime(root)
    qv_labels = {
        str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())
    }
    arms = ("TG_single", "TG5_M2M4_max", "TG5_M2M4_mean") + tuple(DIMENSIONS)
    per_case, flat, metrics = {}, [], {}
    with h5py.File(binding["mr_labels"], "r") as mr_labels:
        for row in spec["cases"]:
            key, curves = row["key"], predictions[row["key"]]
            metrics[key] = official_case_metrics(row, curves, qv_labels, mr_labels, qv, helpers)
            verify_old_metrics(root, key, metrics[key])
            if row["dataset"] == "qv":
                scores = {a: curves[a] for a in arms}
                targets = {"VeryGood": qv_truth(row, qv_labels, qv)}
                dt = [min(2, row["annotation_duration"] - 2 * i) for i in range(len(curves["TG_single"]))]
            else:
                gt = np.asarray(mr_labels[row["vid"]]["gtscore"][:])
                hd = {a: helpers["hd_metrics"](curves[a], gt) for a in arms}
                scores = {a: hd[a]["pred_5s_scores"] for a in arms}
                targets = hd["TG_single"]["gt_binary"]
                dt = [min(5, row["duration"] - 5 * i) for i in range(len(scores["TG_single"]))]
            alloc = {a: budget_allocation(v, dt) for a, v in scores.items()}
            compared = {
                criterion: {a: comparison(alloc["TG_single"], alloc[a], target, dt) for a in arms}
                for criterion, target in targets.items()
            }
            per_case[key] = {"dataset": row["dataset"], "comparisons": compared}
            write_json(
                out / (key + ".json"),
                per_case[key]
                | {
                    "allocation_seconds": {a: v.tolist() for a, v in alloc.items()},
                    "cell_durations": dt,
                },
            )
            for criterion, comparisons in compared.items():
                for arm, stats in comparisons.items():
                    flat.append(
                        {
                            "key": key,
                            "dataset": row["dataset"],
                            "criterion": criterion,
                            "arm": arm,
                            "positive_annotator_count": stats["positive_annotator_count"],
                            "annotator_count": stats["annotator_count"],
                            **stats["mean"],
                        }
                    )
    summary = {}
    for ds, criteria in (("qv", ("VeryGood",)), ("mrhisum", ("50", "15"))):
        summary[ds] = {}
        for criterion in criteria:
            summary[ds][criterion] = {}
            for arm in arms:
                entries = [v["comparisons"][criterion][arm] for v in per_case.values() if v["dataset"] == ds]
                summary[ds][criterion][arm] = {
                    "query_video_count": len(entries),
                    "recall_defined_cases": sum(v["mean"]["base_recall_pct"] is not None for v in entries),
                    "positive_annotators": sum(v["positive_annotator_count"] for v in entries),
                    "all_annotators": sum(v["annotator_count"] for v in entries),
                    **mean_dicts([v["mean"] for v in entries]),
                }
    write_json(
        out / "analysis.json",
        {
            "summary": summary,
            "per_case": per_case,
            "metrics": metrics,
            "new_model_calls": 0,
            "gpu_seconds": 0,
            "old_metrics_reproduced": True,
        },
    )
    with (out / "per_case.csv").open("w") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(flat[0]))
        writer.writeheader()
        writer.writerows(flat)
    lines = [
        "# QV20／Mr.HiSum20：旧TG曲线的互补性诊断",
        "",
        "固定每条10%时长，比较各维度是否补到单query漏检、又损失多少原命中。旧预测直接复用，新增模型调用为0。",
        "",
        "| 数据集/标签 | 曲线 | 单query召回% | 本曲线召回% | 新增命中pp | 损失命中pp | 并集实际秒数 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for ds, criteria in summary.items():
        for criterion, values in criteria.items():
            for arm, m in values.items():
                lines.append(
                    f"| {ds}/{criterion} | {arm} | {m['base_recall_pct']:.2f} | {m['value_recall_pct']:.2f} | {m['added_positive_recall_pp']:.2f} | {m['lost_positive_recall_pp']:.2f} | {m['union_selected_seconds']:.2f} |"
                )
    lines += [
        "",
        "QV分别计算三个标注者后求均值；零正例的召回记为未定义并公开分母，未合并标签。Mr.HiSum沿用官方5秒均值及top50/top15标签；本诊断的10%时长选取不替代原15%摘要选片器。",
        "并集通常使用更多时长，不能将并集召回上升当作同预算新方法收益。全部40条保留；QV20实际来自6条源视频，属于已经观察过结果的诊断集。新查询及完整名单在本分析读标签前冻结，不据此改词。",
    ]
    (out / "REPORT.md").write_text("\n".join(lines) + "\n")
    verify_prior(root)
    write_json(
        out / "complete.json",
        {
            "completed": 40,
            "new_model_calls": 0,
            "analysis_sha256": file_digest(out / "analysis.json"),
            "old_outputs_unchanged": True,
        },
    )
    print({"complementarity_completed": 40, "new_model_calls": 0}, flush=True)


def evaluate(root):
    from .tg_query_transfer import ARCHIVE, NEW_ARMS, OLD_ARMS, REPORT, VERSION, questions, verify

    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or any(
        worker_is_alive(root, e) for e in exits["exits"].values()
    ):
        raise ValueError("CPU evaluation must follow all worker exits")
    verify_prior(root)
    predictions, frozen, missing = {}, {}, []
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        old = old_curves(root, row)
        curves = {a: old[a] for a in OLD_ARMS} | dict.fromkeys(NEW_ARMS)
        if not (folder / "complete.json").exists():
            missing.append(key)
        else:
            for name, sha in read(folder / "complete.json")["files"].items():
                if file_digest(folder / name) != sha:
                    raise ValueError("Prediction changed before evaluation")
                frozen[str(folder / name)] = sha
            new, dense = read(folder / "prediction.json"), read(folder / "dense.json")
            record = read(root / "inputs" / key / "input.json")
            if new["questions"] != questions(row) or new["bounds"] != record["score_bounds"]:
                raise ValueError("New query/time contract changed")
            for arm in NEW_ARMS:
                rebuilt = project_curve(
                    new["curves"][arm], new["bounds"], row["annotation_duration"], row["grid_seconds"]
                )
                if rebuilt != dense[arm]:
                    raise ValueError("Native projection changed")
                curves[arm] = validate_dense(dense[arm], row["annotation_duration"], row["grid_seconds"])
        predictions[key] = curves
    write_json(
        root / "prediction_freeze.json",
        {
            "files": frozen,
            "missing": missing,
            "full_denominators": {"qv": 20, "mrhisum": 20},
            "new_predictions_evaluated": False,
            "old_labels_previously_used_for_complementarity": True,
        },
    )
    binding, qv, helpers, h5py, _ = checked_runtime(root)
    qv_labels = {
        str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())
    }
    per_case, shapes = {}, {}
    with h5py.File(binding["mr_labels"], "r") as mr_labels:
        for row in spec["cases"]:
            key, curves = row["key"], predictions[row["key"]]
            per_case[key] = official_case_metrics(row, curves, qv_labels, mr_labels, qv, helpers)
            verify_old_metrics(root, key, per_case[key])
            shapes[key] = {
                a: {
                    "mean": float(np.mean(v)),
                    "std": float(np.std(v)),
                    "unique": len(set(v)),
                    "min": float(min(v)),
                    "max": float(max(v)),
                }
                for a, v in curves.items()
                if v is not None
            }
    arms = OLD_ARMS + NEW_ARMS
    summary, differences = {}, {}
    for ds in ("qv", "mrhisum"):
        rows = [r for r in spec["cases"] if r["dataset"] == ds]
        summary[ds] = {a: mean_dicts([per_case[r["key"]][a] for r in rows]) for a in arms}
        metric = "VeryGood_mAP" if ds == "qv" else "mAP50"
        differences[ds] = {}
        for arm in NEW_ARMS:
            comparator = "old_" + arm.split("_", 1)[1]
            delta = [per_case[r["key"]][arm][metric] - per_case[r["key"]][comparator][metric] for r in rows]
            differences[ds][arm] = {
                "comparator": comparator,
                "metric": metric,
                "mean_delta_pp": float(np.mean(delta)),
                "improved": sum(d > 1e-8 for d in delta),
                "worse": sum(d < -1e-8 for d in delta),
                "tied": sum(abs(d) <= 1e-8 for d in delta),
                "denominator": 20,
            }
    attempts = successes = tokens = 0
    hashes, ids = {}, set()
    for path in root.glob("shard_*/requests.jsonl"):
        hashes[str(path)] = file_digest(path)
        for event in map(json.loads, path.read_text().splitlines()):
            if event["question"]["task"] != "grounding" or not event["question"]["id"].startswith(
                VERSION + ":"
            ):
                raise ValueError("Unexpected query in new ledger")
            if event["status"] == "started":
                if event["question"]["id"] in ids:
                    raise ValueError("Unexpected repeated query")
                ids.add(event["question"]["id"])
                attempts += 1
                tokens += event["input_tokens"]
            successes += event["status"] == "complete"
    if (
        attempts > 160
        or tokens > spec["max_logical_input_tokens"]
        or exits["gpu_seconds"] > spec["max_gpu_seconds"]
    ):
        raise ValueError("Independent allocation exceeded")
    if not missing and (
        attempts != 160
        or successes != 160
        or tokens != read(root / "cpu_contracts.json")["exact_total_logical_tokens"]
    ):
        raise ValueError("Completed accounting differs from frozen plan")
    result = {
        "status": "complete" if not missing else "incomplete",
        "completed": 40 - len(missing),
        "denominators": {"qv": 20, "mrhisum": 20},
        "missing": missing,
        "summary": summary,
        "per_case": per_case,
        "score_shapes": shapes,
        "paired_query_differences": differences,
        "cost": {
            "attempts": attempts,
            "successes": successes,
            "logical_input_tokens": tokens,
            "gpu_seconds": exits["gpu_seconds"],
            "worker_starts": exits["worker_starts"],
            "retries": 0,
            "ledger_sha256": hashes,
        },
        "old_outputs_unchanged": True,
        "old_metrics_reproduced": True,
        "control_model_calls": 0,
        "event_query_highlight_AP_is_not_event_recognition_accuracy": True,
    }
    write_json(root / "results.json", result)
    lines = [
        "# QV20／Mr.HiSum20：TG查询表达对照",
        "",
        f"完成{result['completed']}/40条，固定每数据集20条；仅新增动作、情绪两维的短版与具体可见事件版，共{attempts}/160次TG调用。",
        "",
        "| 方法 | QV VeryGood mAP | QV Hit1 | Mr.HiSum mAP50 | mAP15 | 摘要F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for arm in arms:
        q, m = summary["qv"][arm], summary["mrhisum"][arm]
        lines.append(
            f"| {arm} | {q['VeryGood_mAP']:.4f} | {q['VeryGood_Hit1']:.2f} | {m['mAP50']:.4f} | {m['mAP15']:.4f} | {m['F1']:.4f} |"
        )
    lines += [
        "",
        "## 同维度配对变化",
        "",
        "| 数据集 | 新查询 | 相对旧查询AP变化pp | 改善/下降/持平 |",
        "|---|---|---:|---|",
    ]
    for ds, values in differences.items():
        for arm, d in values.items():
            lines.append(
                f"| {ds} | {arm} | {d['mean_delta_pp']:+.4f} | {d['improved']}/{d['worse']}/{d['tied']} |"
            )
    lines += [
        "",
        "## 解释与复现边界",
        "",
        "旧动作、情绪来自M2/M4长规则；short压缩规则，event使用统一具体可见动作／反应模板。QV逐条保留原query约束；Mr.HiSum无人工query，未按视频内容定制事件。具体事件模板缩窄覆盖范围，与SVHighlights按运动定制的事件词并不等价。",
        "相同VideoJev-4B、原2fps/最多512帧和16384视觉token预算，逐条像素、PTS、时间前缀、TG输出mask及投影校验不变。每条首题在官方Cached模式内建缓存，其后三题命中；无额外fresh、预热或repeat调用。",
        "QV为20个query、6条源视频；Mr.HiSum为20条视频，均为先前固定诊断样本，不能据此作全量或未见测试集泛化结论。模板和名单在本轮互补性分析读取GT前冻结；失败计入完整20条分母、零重试。",
        "评价仍为原高光指标，非这些具体事件的独立识别准确率。TG概率表示文本匹配，不自动等同价值强度。未新增融合调参、采样、音频、QA、L2/L3。摘要F1仍用原KTS与15%选片器。",
        f"成功{successes}次；逻辑输入token {tokens:,}；新增GPU生命周期合计{exits['gpu_seconds']:.3f}秒，{exits['worker_starts']}个worker。旧预测、旧账本和所有对照指标均核验未改变。",
        "逐条AP、原始logit/概率、各维度查询、评分统计、账本、源码和输入哈希见同名docs/artifacts归档。",
    ]
    text = "\n".join(lines) + "\n"
    (root / "REPORT.md").write_text(text)
    REPORT.write_text(text)
    with (root / "per_case.csv").open("w") as handle:
        rows = [
            {"dataset": r["dataset"], "key": r["key"], "arm": a, "metric": m, "value": v}
            for r in spec["cases"]
            for a, ms in per_case[r["key"]].items()
            for m, v in ms.items()
        ]
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    verify_prior(root)
    write_json(
        root / "complete.json",
        {
            "status": result["status"],
            "completed": result["completed"],
            "results_sha256": file_digest(root / "results.json"),
            "report_sha256": file_digest(root / "REPORT.md"),
            "old_outputs_unchanged": True,
        },
    )
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for path in root.rglob("*"):
        if path.is_file() and path.suffix in (".json", ".jsonl", ".py", ".md", ".log", ".csv"):
            target = ARCHIVE / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    print({"completed": result["completed"], "summary": summary}, flush=True)
