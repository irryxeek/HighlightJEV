"""Frozen-curve CPU fusion and original-metric evaluation for context weights."""

import csv
import json
import os
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import DIMENSIONS, file_digest, write_json
from .evaluate_l1 import validate_dense
from .full_eval import paired_cluster_interval
from .process_guard import worker_is_alive
from .query_transfer_analysis import checked_runtime, official_case_metrics, old_curves, verify_old_metrics
from .tg_full import verify_prior
from .tg_pilot import project_curve
from .tg_svh_context import weight_decision, weighted_curve

PRIMARY = "TG5_context_weighted"
CONTROLS = ("TG5_M2M4_mean", "TG_single", "TG5_M2M4_max", "outcome", "QA5")


def evaluate(root):
    from .tg_qv_mr_context import ARCHIVE, ARMS, REPORT, VERSION, questions, verify

    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only post-exit evaluation required")
    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if any(worker_is_alive(root, e) for e in exits["exits"].values()):
        raise ValueError("Model worker still active")
    verify_prior(root)
    reference = Path(spec["reference_root"])
    predictions, frozen, missing, weights = {}, {}, [], {}
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        controls = old_curves(root, row)
        predictions[key] = {a: controls[a] for a in ARMS if a != PRIMARY} | {PRIMARY: None}
        if not (folder / "complete.json").exists():
            missing.append(key)
            continue
        for name, sha in read(folder / "complete.json")["files"].items():
            if file_digest(folder / name) != sha:
                raise ValueError("New QA outputs changed before evaluation")
            frozen[str(folder / name)] = sha
        answer = read(folder / "weights.json")
        if answer["questions"] != questions(row):
            raise ValueError("Importance query differs from frozen contract")
        decision = weight_decision(answer["option_probabilities"])
        if any(answer[k] != value for k, value in decision.items()):
            raise ValueError("Saved weights differ from original conversion")
        weights[key] = answer
        old = read(reference / "cases" / key / "prediction.json")
        record = read(root / "inputs" / key / "input.json")
        if old["bounds"] != record["score_bounds"]:
            raise ValueError("Old TG timeline changed")
        native = weighted_curve(old["dimension_probabilities"], answer["weights"])
        dense = project_curve(native, old["bounds"], row["annotation_duration"], row["grid_seconds"])
        predictions[key][PRIMARY] = validate_dense(dense, row["annotation_duration"], row["grid_seconds"])
        if answer["fallback"] and predictions[key][PRIMARY] != controls["TG5_M2M4_mean"]:
            raise ValueError("Fallback changed the original mean or tie order")
        write_json(
            folder / "weighted_prediction.json",
            {
                "native_scores": native,
                "dense": dense,
                "original_TG_prediction_sha256": file_digest(reference / "cases" / key / "prediction.json"),
                "weights_sha256": file_digest(folder / "weights.json"),
                "new_TG_calls": 0,
                "new_model_prediction": False,
                "fusion": "sum of video/query-global weights times old native probabilities",
            },
        )
        frozen[str(folder / "weighted_prediction.json")] = file_digest(folder / "weighted_prediction.json")
    write_json(
        root / "prediction_freeze.json",
        {
            "files": frozen,
            "missing": missing,
            "full_denominators": {"qv": 20, "mrhisum": 20},
            "new_labels_accessed": False,
            "new_TG_calls": 0,
            "old_labels_previously_viewed": True,
        },
    )
    binding, qv, helpers, h5py, _ = checked_runtime(root)
    labels_qv = {
        str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())
    }
    old_result = read(reference / "results.json")
    per_case = {}
    with h5py.File(binding["mr_labels"], "r") as labels_mr:
        for row in spec["cases"]:
            key = row["key"]
            per_case[key] = official_case_metrics(row, predictions[key], labels_qv, labels_mr, qv, helpers)
            verify_old_metrics(root, key, per_case[key])
            if any(
                abs(value - old_result["per_case"][key]["outcome"][metric]) > 1e-8
                for metric, value in per_case[key]["outcome"].items()
            ):
                raise ValueError("Old outcome control did not reproduce")
    summary, paired, weight_summary = {}, {}, {}
    for ds in ("qv", "mrhisum"):
        rows = [r for r in spec["cases"] if r["dataset"] == ds]
        metrics = list(per_case[rows[0]["key"]][PRIMARY])
        summary[ds] = {
            a: {m: float(np.mean([per_case[r["key"]][a][m] for r in rows])) for m in metrics} for a in ARMS
        }
        paired[ds] = {
            a: {
                m: paired_cluster_interval(
                    [per_case[r["key"]][PRIMARY][m] - per_case[r["key"]][a][m] for r in rows],
                    [r["source_video"] for r in rows],
                )
                for m in metrics
            }
            for a in CONTROLS
        }
        valid = [r for r in rows if r["key"] in weights]
        vectors = [weights[r["key"]]["weights"] for r in valid]
        weight_summary[ds] = {
            "full_denominator": 20,
            "completed": len(valid),
            "fallback_count": sum(weights[r["key"]]["fallback"] for r in valid),
            "fallback_reasons": dict(
                Counter(weights[r["key"]]["fallback_reason"] for r in valid if weights[r["key"]]["fallback"])
            ),
            "unknown_dimensions": dict(
                Counter(d for r in valid for d in weights[r["key"]]["unknown_dimensions"])
            ),
            "mean_weights": {
                d: float(np.mean([w[d] for w in vectors])) if vectors else None for d in DIMENSIONS
            },
            "min_weights": {d: float(min(w[d] for w in vectors)) if vectors else None for d in DIMENSIONS},
            "max_weights": {d: float(max(w[d] for w in vectors)) if vectors else None for d in DIMENSIONS},
            "exact_uniform_cases": sum(all(w[d] == 0.2 for d in DIMENSIONS) for w in vectors),
            "mean_L1_distance_from_uniform": float(
                np.mean([sum(abs(w[d] - 0.2) for d in DIMENSIONS) for w in vectors])
            )
            if vectors
            else None,
            "exact_score_curve_equal_to_mean_cases": sum(
                predictions[r["key"]][PRIMARY] == predictions[r["key"]]["TG5_M2M4_mean"] for r in valid
            ),
        }
    attempts = tokens = successes = 0
    ids, hashes, phases = set(), {}, Counter()
    expected_ids = {q["id"] for r in spec["cases"] for q in questions(r)}
    for path in root.glob("shard_*/requests.jsonl"):
        hashes[str(path)] = file_digest(path)
        for event in map(json.loads, path.read_text().splitlines()):
            q = event["question"]
            if q["task"] != "choice" or q["id"] not in expected_ids or not q["id"].startswith(VERSION + ":"):
                raise ValueError("Only frozen importance QA calls are allowed")
            if event["status"] == "started":
                if q["id"] in ids:
                    raise ValueError("Repeated importance request")
                ids.add(q["id"])
                attempts += 1
                tokens += event["input_tokens"]
                phases[event["phase"]] += 1
            successes += event["status"] == "complete"
    if (
        attempts > 200
        or tokens > spec["max_logical_input_tokens"]
        or exits["gpu_seconds"] > spec["max_gpu_seconds"]
    ):
        raise ValueError("Independent allocation exceeded")
    if not missing and (
        attempts != 200
        or successes != 200
        or ids != expected_ids
        or tokens != read(root / "cpu_contracts.json")["exact_total_logical_tokens"]
    ):
        raise ValueError("Complete ledger differs from frozen allocation")
    result = {
        "status": "complete" if not missing else "incomplete",
        "completed": 40 - len(missing),
        "denominators": {"qv": 20, "mrhisum": 20},
        "missing": missing,
        "summary": summary,
        "per_case": per_case,
        "paired_weighted_minus_control": paired,
        "weights": {
            k: {
                f: v[f] for f in ("weights", "judgments", "fallback", "fallback_reason", "unknown_dimensions")
            }
            for k, v in weights.items()
        },
        "weight_summary": weight_summary,
        "cost": {
            "attempts": attempts,
            "successes": successes,
            "logical_input_tokens": tokens,
            "generated_tokens": 0,
            "gpu_seconds": exits["gpu_seconds"],
            "worker_starts": exits["worker_starts"],
            "retries": 0,
            "ledger_sha256": hashes,
            "phases": dict(phases),
        },
        "prior_costs_separate": {
            "M2M4_TG": {
                "shards": old_result["new_costs"],
                "worker_lifecycle": old_result["worker_lifecycle"],
            },
            "SVH_weight_policy_reference": read(Path(spec["policy_reference_root"]) / "results.json")["cost"],
        },
        "control_model_calls": 0,
        "new_TG_calls": 0,
        "old_outputs_unchanged": True,
        "old_metrics_reproduced": True,
        "visual_vs_request_prior_effect_not_isolated": True,
        "same_development_scope_not_full_dataset": True,
    }
    write_json(root / "results.json", result)
    text = report(result, root)
    (root / "REPORT.md").write_text(text)
    REPORT.write_text(text)
    with (root / "per_case.csv").open("w") as stream:
        flat = [
            {"dataset": r["dataset"], "key": r["key"], "arm": a, "metric": m, "value": v}
            for r in spec["cases"]
            for a, ms in per_case[r["key"]].items()
            for m, v in ms.items()
        ]
        writer = csv.DictWriter(stream, fieldnames=list(flat[0]))
        writer.writeheader()
        writer.writerows(flat)
    with (root / "weights.csv").open("w") as stream:
        flat = [
            {
                "dataset": r["dataset"],
                "key": r["key"],
                "source_video": r["source_video"],
                "fallback": weights[r["key"]]["fallback"],
                "fallback_reason": weights[r["key"]]["fallback_reason"],
                **weights[r["key"]]["weights"],
            }
            for r in spec["cases"]
            if r["key"] in weights
        ]
        if flat:
            writer = csv.DictWriter(stream, fieldnames=list(flat[0]))
            writer.writeheader()
            writer.writerows(flat)
    verify_prior(root)
    write_json(
        root / "complete.json",
        {
            "status": result["status"],
            "completed": result["completed"],
            "results_sha256": file_digest(root / "results.json"),
            "report_sha256": file_digest(root / "REPORT.md"),
            "old_outputs_unchanged": True,
            "new_TG_calls": 0,
            "control_model_calls": 0,
        },
    )
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for path in root.rglob("*"):
        if (
            path.is_file()
            and "__pycache__" not in path.parts
            and path.suffix in (".json", ".jsonl", ".py", ".md", ".csv", ".log")
        ):
            target = ARCHIVE / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    print(
        {"completed": result["completed"], "summary": summary, "weight_summary": weight_summary}, flush=True
    )


def report(result, root):
    labels = {
        "TG_single": "单query TG",
        "TG5_M2M4_max": "原五维TG max",
        "TG5_M2M4_mean": "原五维TG等权平均",
        PRIMARY: "全片上下文自适应加权",
        "outcome": "原结果价值TG",
        "QA5": "原五维QA（参考）",
    }
    lines = [
        "# QV20／Mr.HiSum20：全片上下文自适应五维加权",
        "",
        f"完成{result['completed']}/40条；复用旧M2/M4五维TG，仅新增全片重要性QA。与SVHighlights采用相同的0–5＋U选择题、条件期望、归一化和等权回退规则。",
        "",
        "## 完整指标（%）",
        "",
        "| 方法 | QV VeryGood mAP | QV Hit1 | Mr.HiSum mAP50 | mAP15 | 摘要F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for arm, label in labels.items():
        q, m = result["summary"]["qv"][arm], result["summary"]["mrhisum"][arm]
        lines.append(
            f"| {label} | {q['VeryGood_mAP']:.4f} | {q['VeryGood_Hit1']:.2f} | {m['mAP50']:.4f} | {m['mAP15']:.4f} | {m['F1']:.4f} |"
        )
    lines += [
        "",
        "## 自适应加权相对对照（百分点）",
        "",
        "| 数据集/指标 | 对照 | 均值差 | 配对95%区间 | 提升/下降/持平 |",
        "|---|---|---:|---|---|",
    ]
    for ds, values in result["paired_weighted_minus_control"].items():
        for arm, metrics in values.items():
            for name, p in metrics.items():
                lo, hi = p["bootstrap_95ci_pp"]
                lines.append(
                    f"| {ds}/{name} | {labels[arm]} | {p['mean_pp']:+.4f} | [{lo:+.4f}, {hi:+.4f}] | {p['improved']}/{p['worse']}/{p['unchanged']} |"
                )
    lines += [
        "",
        "QV以6条源视频聚类重采样，Mr.HiSum以20条视频重采样；seed42，10,000次。区间为本诊断样本内的探索性读数，不能代表全量泛化或经多重比较校正的显著性。",
        "",
        "## 权重与回退",
        "",
        "| 数据集 | 结果 | 信息 | 情绪 | 动作 | 感官 | 等权回退 |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for ds, stats in result["weight_summary"].items():
        values = " | ".join(
            f"{100 * stats['mean_weights'][d]:.2f}%" if stats["mean_weights"][d] is not None else "未完成"
            for d in DIMENSIONS
        )
        lines.append(f"| {ds} | {values} | {stats['fallback_count']}/{stats['completed']}完成条目 |")
    lines += [
        "",
        "每条完整权重、0–5期望值、七项原始概率及U标记见weights.csv、results.json和cases/*/weights.json。统计包括预设等权回退；技术失败始终计入各20条完整指标分母。",
        "",
        "| 样本 | 结果 | 信息 | 情绪 | 动作 | 感官 | 回退 |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for key, v in result["weights"].items():
        values = " | ".join(f"{100 * v['weights'][d]:.2f}%" for d in DIMENSIONS)
        lines.append(f"| {key} | {values} | {v['fallback_reason'] or '否'} |")
    cost = result["cost"]
    lines += [
        "",
        "## 方法与解释边界",
        "",
        "权重由同一VideoJev-4B、同一全片采样视觉上下文和原请求产生。QV保留原query，因此每个video-query一组权重；Mr.HiSum保留通用高光请求。不是先生成全文描述，也不是对每个片段重新QA评分。",
        "五个维度分别判断对任务的全片重要性，不把出现频率等同重要性。U获最高概率（含并列）时该维未知；任一维未知或全零时整条回退旧等权。否则对数值选项条件期望归一化，全时间轴共享同一权重向量。先在旧原生TG格加权，再沿用原QV2秒/Mr.HiSum1秒投影与原评价。",
        "新增重要性QA沿用SVH规则，但模型没有专门校准为权重预测器；相同实现不保证适用于所有数据集。没有无视觉/仅query的权重对照，无法将权重变化单独归因于视觉token。",
        "本轮没有使用上一轮动作/情绪简写或具体事件曲线；仅改变旧M2/M4五维曲线的融合权重，没有重新标定概率、原query乘法或改变采样、摘要选片器。原五维QA是成本与调用粒度不同的旧参考。",
        "相对等权改善才能支持本次加权有收益；相对单query也改善，才支持整套方案超过基线。完整名单固定，不按GT选择最佳维度或删失败；这些是已看过结果的20＋20开发样本，不是全量或独立test。",
        "",
        "## 成本与产物",
        "",
        f"新增QA {cost['attempts']}/200，成功{cost['successes']}；逻辑输入token {cost['logical_input_tokens']:,}；GPU生命周期{cost['gpu_seconds']:.3f}秒，{cost['worker_starts']}个worker。零重试、零新TG调用、零旧对照重跑。",
        "每条首个正式QA在官方Cached内建视频前缀，后四题命中；没有额外预热、fresh或repeat请求。旧GPU缓存已释放，同原帧重新构建上下文计入本轮费用。",
        f"运行目录：`{root}`。全部旧预测、账本和逐条对照指标已核验，旧成本单独保留。本轮没有推送。",
    ]
    return "\n".join(lines) + "\n"
