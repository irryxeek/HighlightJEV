"""CPU-only full-denominator evaluation of the frozen conditional Decision QA pilot."""

import json
import os
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import digest, file_digest, probabilities, write_json
from .decision_full import ARCHIVE, REFERENCE, REPORT, dense_from_windows
from .decision_types import interpret_window
from .evaluate_l1 import validate_dense
from .full_eval import paired_cluster_interval
from .process_guard import worker_is_alive
from .query_transfer_analysis import checked_runtime, official_case_metrics
from .tg_full import load_qa_scores as qv_qa_scores
from .tg_full import verify_prior
from .tg_mr_full import load_qa_scores as mr_qa_scores


def account(path):
    started, ended, ids = {}, {}, set()
    if path.exists():
        for line in path.read_text().splitlines():
            r = json.loads(line)
            a = r["attempt"]
            if r["status"] == "started":
                if a != len(started) + 1 or r["question"]["id"] in ids or r["qa_batch_size"] != 1:
                    raise ValueError("Non-contiguous, repeated, or batched call")
                if digest(r["question"]) != r["question_sha256"]:
                    raise ValueError("Request hash mismatch")
                ids.add(r["question"]["id"])
                started[a] = r
            elif r["status"] in {"complete", "failed"}:
                if a not in started or a in ended:
                    raise ValueError("Uncharged or repeated completion")
                if any(r[k] != started[a][k] for k in ("question_sha256", "input_tokens", "phase")):
                    raise ValueError("Completion changes charged input")
                if r["status"] == "complete":
                    probabilities(r["probabilities"], len(r["question"]["options"]))
                ended[a] = r
            else:
                raise ValueError("Unknown ledger state")
    return {"attempts": len(started), "successes": sum(r["status"] == "complete" for r in ended.values()),
            "failures": sum(r["status"] == "failed" for r in ended.values()),
            "unfinished": len(started)-len(ended), "logical_input_tokens": sum(r["input_tokens"] for r in started.values()),
            "ledger_sha256": file_digest(path) if path.exists() else None}


def evaluate(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Explicit CPU-only evaluation required")
    spec, exits = read(root / "scope.json"), read(root / "all_workers_exited.json")
    for e in exits["exits"].values():
        if worker_is_alive(root, e):
            raise RuntimeError("Owned model worker still exists")
    verify_prior(root)
    costs = [account(root / f"shard_{i}/requests.jsonl") | {"shard": i} for i in range(4)]
    if (sum(c["attempts"] for c in costs) > spec["max_attempts"]
            or sum(c["logical_input_tokens"] for c in costs) > spec["max_logical_input_tokens"]
            or exits["worker_starts"] > spec["max_worker_starts"]):
        raise ValueError("Run exceeded frozen request/token/worker budget")
    predictions, files, diagnostics = {}, {}, {}
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        values = None
        if (folder / "complete.json").exists():
            for name, sha in read(folder / "complete.json")["files"].items():
                if file_digest(folder / name) != sha:
                    raise ValueError("Completed prediction changed")
                files[str((folder / name).relative_to(root))] = sha
            result = read(folder / "conditional.json")
            items = read(root / "inputs" / key / "questions.json")
            recomputed = [interpret_window(items, result["answers"], w, row["dataset"], True) for w in row["windows"]]
            if recomputed != result["windows"]:
                raise ValueError("Saved conditional interpretation does not reproduce")
            cells = dense_from_windows(recomputed, row["duration"], row["grid_seconds"])
            if cells != read(folder / "dense.json"):
                raise ValueError("Saved native curve does not reproduce")
            values = validate_dense(cells, row["duration"], row["grid_seconds"])
            ds = [d for w in recomputed for d in w["dimensions"].values()]
            diagnostics[key] = {"status": "complete", "windows": len(recomputed),
                "unknown_windows": sum(w["fusion"] is None for w in recomputed),
                "numeric_windows": sum(w["fusion"] is not None for w in recomputed),
                "presence": dict(Counter(d["presence"]["state"] for d in ds)),
                "dimension_status": dict(Counter(d["status"] for d in ds)),
                "eligibility": dict(Counter(w["eligibility"] for w in recomputed)),
                "candidate": dict(Counter(w["candidate"]["state"] for w in recomputed)),
                "primary_type": dict(Counter(w["primary_type"]["type"] for w in recomputed)),
                "new_questions": result["new_questions"], "reused_questions": result["reused_questions"],
                "skipped_questions": len(result["questions_skipped"]), "unique_exported_scores": len(set(values))}
        else:
            diagnostics[key] = {"status": "failed_or_unattempted", "metrics_policy": "zero credit, retain in denominator"}
        predictions[key] = {"C_conditional_L1": values,
            "TG_single": validate_dense(read(Path(row["single_tg_source"]) / "dense.json"),
                                          row["annotation_duration"], row["grid_seconds"]),
            "QA5_original": qv_qa_scores(row) if row["dataset"] == "qv" else mr_qa_scores(row)}
    write_json(root / "prediction_freeze.json", {"files": files, "diagnostics": diagnostics,
        "all40_retained": True, "label_values_not_yet_read": True,
        "exits_sha256": file_digest(root / "all_workers_exited.json")})
    binding, qv, helpers, h5py, _ = checked_runtime(root)
    qv_labels = {str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())}
    old = read(REFERENCE / "results.json")["per_case"]
    per_case = {}
    with h5py.File(binding["mr_labels"], "r") as mr_labels:
        for row in spec["cases"]:
            key = row["key"]
            per_case[key] = official_case_metrics(row, predictions[key], qv_labels, mr_labels, qv, helpers)
            for new_arm, old_arm in (("QA5_original", "QA5"), ("TG_single", "TG_single")):
                if any(abs(v - old[key][old_arm][m]) > 1e-8 for m, v in per_case[key][new_arm].items()):
                    raise ValueError("Old metric failed to reproduce: " + key)
    summaries, paired, coverage = {}, {}, {}
    for dataset in ("qv", "mrhisum"):
        rows = [r for r in spec["cases"] if r["dataset"] == dataset]
        metrics = list(per_case[rows[0]["key"]]["C_conditional_L1"])
        summaries[dataset] = {a: {m: float(np.mean([per_case[r["key"]][a][m] for r in rows])) for m in metrics}
                              for a in spec["reported_arms"]}
        paired[dataset] = {a: {m: paired_cluster_interval(
            [per_case[r["key"]]["C_conditional_L1"][m]-per_case[r["key"]][a][m] for r in rows],
            [r["source_video"] for r in rows]) for m in metrics} for a in ("TG_single", "QA5_original")}
        complete = [diagnostics[r["key"]] for r in rows if diagnostics[r["key"]]["status"] == "complete"]
        coverage[dataset] = {"videos": len(complete), "denominator": 20,
            **{k: sum(x[k] for x in complete) for k in ("windows", "numeric_windows", "unknown_windows", "skipped_questions")},
            "all_unknown_videos": sum(x["numeric_windows"] == 0 for x in complete),
            "source_videos": len({r["source_video"] for r in rows})}
    completed = sum(x["status"] == "complete" for x in diagnostics.values())
    result = {"status": "complete" if completed == 40 and all(e["exit_code"] == 0 for e in exits["exits"].values()) else "partial_failed",
        "completed": completed, "denominators": {"qv": 20, "mrhisum": 20},
        "summary": summaries, "per_case": per_case, "paired_C_minus_control": paired,
        "coverage": coverage, "diagnostics": diagnostics, "costs": costs,
        "attempts": sum(c["attempts"] for c in costs), "successes": sum(c["successes"] for c in costs),
        "logical_input_tokens": sum(c["logical_input_tokens"] for c in costs),
        "gpu_seconds": exits["gpu_seconds"], "worker_starts": exits["worker_starts"],
        "reused_questions": spec["reused_questions"], "retries": 0,
        "old_outputs_unchanged": True, "old_metrics_reproduced": True,
        "scope": "fixed previously viewed development subsets, not full datasets",
        "metrics_type": "highlight detection; no new grounding or L2/L3 run",
        "unknown_policy": "retain null and coverage; export -1 sentinel without replacing missing evidence by zero",
        "comparison_limit": "multi-component method comparison, not isolated causal effect; QV20 has six source clusters",
        "score_scale": "C 0..4, old QA 0..5, TG 0..1; preserve raw scales for the same original Mr selector",
        "prior_costs_separate": {"source": str(REFERENCE), "pilot_ledger_sha256": read(root / "protected_sources.json").get(
            "/ssd/linyifei/highlightjev/runs/l1_decision_conditional_p1_20261116_v1/requests.jsonl")}}
    write_json(root / "results.json", result)
    write_json(root / "complete.json", {"status": result["status"], "completed": completed,
        "results_sha256": file_digest(root / "results.json"), "all_model_workers_exited": True})
    report(result, root)
    ARCHIVE.mkdir(parents=True, exist_ok=False)
    for name in ("scope.json", "results.json", "complete.json", "cpu_prepared.json", "cpu_review.json",
                 "preparation.json", "prediction_freeze.json", "all_workers_exited.json", "protected_sources.json"):
        shutil.copy2(root / name, ARCHIVE / name)
    shutil.copy2(REPORT, ARCHIVE / REPORT.name)
    print(json.dumps({"status": result["status"], "summary": summaries, "coverage": coverage,
                      "attempts": result["attempts"], "gpu_seconds": result["gpu_seconds"]}, ensure_ascii=False), flush=True)
    return result


def report(result, root):
    lines = ["# L1 Decision 条件式 QA：QV20 / Mr.HiSum20 完整时间轴结果", "",
        "2026-11-16。固定旧 QV20（20 个数据集视频，6 个原始视频源）与 Mr.HiSum20；完整 2 秒网格，保持原像素/PTS。",
        "采用官方串行 Cached；维度 No 时跳过后续充分性与评分。评分为真实 0–4 + U；无新增影子审核、批量等价测试、TG、回看或 L2/L3。",
        "", "## 指标", "", "| 方法 | QV VeryGood mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |",
        "|---|---:|---:|---:|---:|---:|"]
    for arm in ("TG_single", "QA5_original", "C_conditional_L1"):
        q, m = result["summary"]["qv"][arm], result["summary"]["mrhisum"][arm]
        lines.append(f"| {arm} | {q['VeryGood_mAP']:.4f} | {q['VeryGood_Hit1']:.2f} | {m['mAP50']:.4f} | {m['mAP15']:.4f} | {m['F1']:.4f} |")
    lines += ["", "## 覆盖与成本", ""]
    for ds, c in result["coverage"].items():
        lines.append(f"- {ds}：{c['videos']}/20 完成；{c['numeric_windows']}/{c['windows']} 窗口有数值，{c['unknown_windows']} 个未知；"
                     f"跳过 {c['skipped_questions']} 次后续问题，整片未知 {c['all_unknown_videos']} 条。")
    lines += [f"- 新增 {result['attempts']} 次尝试、{result['successes']} 次成功、零重试；复用 P1 的 {result['reused_questions']} 个已完成判断。",
              f"- 逻辑输入 token：{result['logical_input_tokens']:,}（每题包含缓存前缀的逻辑长度，非生成 token）；GPU 生命周期合计 {result['gpu_seconds']:.3f} 秒。",
              "", "## 解释边界", "",
              "未知保留为 null，评价导出使用 -1 哨兵；整片未知导致的并列排序成绩不代表有效识别。技术失败按零分保留在完整 20+20 分母。",
              "这是旧开发子集上的方案比较，多个判断/门控同时变化，不是单变量价值收益实验。QV 的配对区间按 6 个原始视频源聚类；统计能力有限。",
              "Mr.HiSum 保留原 KTS/15% 预算选片器及各方法原始分值尺度。旧 QA/TG 的逐条指标必须精确复现。本轮不评价 grounding 或 L2/L3。",
              "", "## 产物", "", f"- 运行目录：`{root}`", f"- 精确指标、配对区间、逐视频诊断：`{root}/results.json`",
              f"- 输入、问题和契约：`{root}/inputs/`；原始调用：`{root}/shard_*/requests.jsonl`；完整输出：`{root}/cases/`。", ""]
    REPORT.write_text("\n".join(lines))
