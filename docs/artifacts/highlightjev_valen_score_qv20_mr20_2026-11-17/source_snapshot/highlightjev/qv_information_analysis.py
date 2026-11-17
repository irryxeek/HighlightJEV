"""Post-exit CPU evaluation of one information-value query and wording control."""

import csv
import json
import os
import shutil
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import file_digest, write_json
from .evaluate_l1 import validate_dense
from .full_eval import paired_cluster_interval
from .process_guard import worker_is_alive
from .query_transfer_analysis import checked_runtime, official_case_metrics, old_curves, verify_old_metrics
from .tg_full import verify_prior
from .tg_pilot import independent_probabilities, project_curve


def evaluate(root):
    from .tg_qv_information import ARCHIVE, NEW_ARMS, OLD_ARMS, REPORT, VERSION, questions, verify

    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only evaluation required")
    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if any(worker_is_alive(root, e) for e in exits["exits"].values()):
        raise ValueError("Wait for all model workers to exit")
    verify_prior(root)
    reference = Path(spec["reference_root"])
    predictions, frozen, missing = {}, {}, []
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        curves = old_curves(root, row)
        curves.update(dict.fromkeys(NEW_ARMS))
        predictions[key] = curves
        if not (folder / "complete.json").exists():
            missing.append(key)
            continue
        for name, sha in read(folder / "complete.json")["files"].items():
            if file_digest(folder / name) != sha:
                raise ValueError("Output changed before evaluation")
            frozen[str(folder / name)] = sha
        pred = read(folder / "prediction.json")
        record = read(root / "inputs" / key / "input.json")
        dense = read(folder / "dense.json")
        if pred["questions"] != questions(row) or pred["bounds"] != record["score_bounds"]:
            raise ValueError("Frozen question/timeline changed")
        if set(pred["curves"]) != set(NEW_ARMS):
            raise ValueError("Unexpected new condition")
        for arm in NEW_ARMS:
            probabilities = independent_probabilities(pred["curves"][arm], record["grid_thw"][0])
            reconstructed = project_curve(
                probabilities, pred["bounds"], row["annotation_duration"], row["grid_seconds"]
            )
            if reconstructed != dense[arm]:
                raise ValueError("Projection changed")
            curves[arm] = validate_dense(dense[arm], row["annotation_duration"], row["grid_seconds"])
    write_json(
        root / "prediction_freeze.json",
        {
            "files": frozen,
            "missing": missing,
            "full_denominator": 20,
            "new_labels_accessed": False,
            "old_labels_previously_viewed": True,
        },
    )
    binding, qv, helpers, _, _ = checked_runtime(root)
    labels = {str(v["qid"]): v for v in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())}
    per_case = {}
    old = read(reference / "results.json")
    for row in spec["cases"]:
        key = row["key"]
        per_case[key] = official_case_metrics(row, predictions[key], labels, None, qv, helpers)
        verify_old_metrics(root, key, per_case[key])
        for metric, value in per_case[key]["information"].items():
            if abs(value - old["per_case"][key]["information"][metric]) > 1e-8:
                raise ValueError("Original information score did not reproduce")
    arms = OLD_ARMS + NEW_ARMS
    summary = {
        a: {
            m: float(np.mean([per_case[r["key"]][a][m] for r in spec["cases"]]))
            for m in ("VeryGood_mAP", "VeryGood_Hit1")
        }
        for a in arms
    }
    paired = {}
    for arm, control in (
        ("information_keyfacts", "TG_single"),
        ("information_keyfacts", "query_control"),
        ("information_keyfacts", "information"),
        ("query_control", "TG_single"),
    ):
        paired[arm + "_minus_" + control] = {
            metric: paired_cluster_interval(
                [
                    per_case[r["key"]][arm][metric] - per_case[r["key"]][control][metric]
                    for r in spec["cases"]
                ],
                [r["source_video"] for r in spec["cases"]],
            )
            for metric in ("VeryGood_mAP", "VeryGood_Hit1")
        }
    expected = {q["id"]: q for row in spec["cases"] for q in questions(row)}
    started, completed, tokens, ledger_hashes = set(), set(), 0, {}
    for path in root.glob("shard_*/requests.jsonl"):
        ledger_hashes[str(path)] = file_digest(path)
        for event in map(json.loads, path.read_text().splitlines()):
            q = event["question"]
            if q != expected.get(q["id"]) or q["task"] != "grounding" or not q["id"].startswith(VERSION):
                raise ValueError("Unexpected model call")
            if event["status"] == "started":
                if q["id"] in started:
                    raise ValueError("Repeated query")
                started.add(q["id"])
                tokens += event["input_tokens"]
            elif event["status"] == "complete":
                if q["id"] not in started or q["id"] in completed:
                    raise ValueError("Invalid completed request")
                completed.add(q["id"])
    if len(started) > 40 or tokens > spec["max_logical_input_tokens"] or exits["gpu_seconds"] > 1200:
        raise ValueError("Independent budget exceeded")
    if not missing and (
        len(completed) != 40
        or started != set(expected)
        or tokens != read(root / "cpu_contracts.json")["exact_total_logical_tokens"]
    ):
        raise ValueError("Complete ledger differs from frozen forty queries")
    info = summary["information_keyfacts"]["VeryGood_mAP"]
    result = {
        "status": "complete" if not missing else "incomplete",
        "completed": 20 - len(missing),
        "denominators": {"qv": 20},
        "missing": missing,
        "summary": summary,
        "per_case": per_case,
        "paired": paired,
        "gates": {
            "point_estimate_above_original_single": info > summary["TG_single"]["VeryGood_mAP"] + 1e-8,
            "point_estimate_above_wording_control": info > summary["query_control"]["VeryGood_mAP"] + 1e-8,
            "both_paired_CIs_above_zero": all(
                paired["information_keyfacts_minus_" + a]["VeryGood_mAP"]["bootstrap_95ci_pp"][0] > 0
                for a in ("TG_single", "query_control")
            ),
            "independent_holdout_validated": False,
        },
        "cost": {
            "attempts": len(started),
            "successes": len(completed),
            "logical_input_tokens": tokens,
            "generated_tokens": 0,
            "gpu_seconds": exits["gpu_seconds"],
            "worker_starts": exits["worker_starts"],
            "retries": 0,
            "ledger_sha256": ledger_hashes,
        },
        "old_control_model_calls": 0,
        "new_wording_control_calls": sum(qid.endswith(":query_control") for qid in started),
        "new_MrHiSum_calls": 0,
        "old_outputs_unchanged": True,
        "old_metrics_reproduced": True,
        "mrhisum_reused_reference": {
            "outcome": old["summary"]["mrhisum"]["outcome"],
            "TG_single": old["summary"]["mrhisum"]["TG_single"],
        },
        "not_equivalent_to_original_M2M4_information_definition": True,
    }
    write_json(root / "results.json", result)
    names = {
        "TG_single": "原单query TG",
        "information": "原M2/M4信息维",
        "TG5_M2M4_mean": "旧五维等权（参考）",
        "TG5_M2M4_max": "旧五维max（参考）",
        "query_control": "仅重述请求",
        "information_keyfacts": "请求相关的关键事实／信息价值",
    }
    lines = [
        "# QV20：单信息维优化与措辞对照",
        "",
        f"完成{result['completed']}/20条。只新增两个TG条件，每条条件一条独立曲线；无融合、无上下文权重。",
        "",
        "| 条件 | VeryGood mAP | Hit@1 |",
        "|---|---:|---:|",
    ]
    for a in arms:
        lines.append(f"| {names[a]} | {summary[a]['VeryGood_mAP']:.4f} | {summary[a]['VeryGood_Hit1']:.2f} |")
    lines += [
        "",
        "## 配对差值",
        "",
        "| 对比 | mAP差值pp | 95%源视频聚类区间 | 升/降/平 |",
        "|---|---:|---|---|",
    ]
    for k, values in paired.items():
        v = values["VeryGood_mAP"]
        lo, hi = v["bootstrap_95ci_pp"]
        lines.append(
            f"| {k} | {v['mean_pp']:+.4f} | [{lo:+.4f}, {hi:+.4f}] | {v['improved']}/{v['worse']}/{v['unchanged']} |"
        )
    lines += [
        "",
        "## 判定与边界",
        "",
        f"预设门槛：`{json.dumps(result['gates'], ensure_ascii=False)}`。",
        "仅超过原query但未超过措辞对照，不能把收益归因于信息价值。两个点估计均超过也只算开发pilot信号，需独立未见源视频验证。",
        "完整QV20来自6条源视频，已经反复查看过结果。按原三标注者VeryGood AP评价，20条分母不变；技术失败整条新条件记0，U不适用于TG。",
        "信息维改为围绕请求揭示关键事实、解释、示范步骤或结果，并限制仅有人说话或出现文字不足以成立；这不同于原M2/M4通用独立观看收益定义。",
        "措辞对照保留相同原query和视觉约束，移除该信息价值句；提示长度差异是不可避免的共同变化。没有增加逐视频定制query、采样或多模态。",
        "旧模型概率投影、评分范围、评价器均沿用；没有按GT挑成功样本、挑最好维度或搜索融合系数。",
        "",
        "## Mr.HiSum已有结果直接复用",
        "",
        "原结果维mAP50=66.7594、mAP15=26.4492、F1=37.8031；单query分别为64.6667、25.8622、36.9142。这里没有新跑Mr.HiSum，也不把已观察开发集正向点估计称为独立验证。",
        "",
        "## 成本与产物",
        "",
        f"新增TG {len(started)}/40次，成功{len(completed)}；逻辑输入token {tokens:,}，生成token0；GPU生命周期{exits['gpu_seconds']:.6f}秒，{exits['worker_starts']}个worker，零重试。",
        f"运行目录：`{root}`。原始概率、输入、prompt、源码、账本、失败记录及旧结果全部保留。未推送。",
    ]
    text = "\n".join(lines) + "\n"
    (root / "REPORT.md").write_text(text)
    REPORT.write_text(text)
    rows = [
        {"key": row["key"], "query": row["query"], "arm": arm, **per_case[row["key"]][arm]}
        for row in spec["cases"]
        for arm in arms
    ]
    with (root / "per_case.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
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
    for p in root.rglob("*"):
        if (
            p.is_file()
            and p.suffix in (".json", ".jsonl", ".csv", ".md", ".log", ".py")
            and "__pycache__" not in p.parts
        ):
            dest = ARCHIVE / p.relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
    print(
        json.dumps({"summary": summary, "gates": result["gates"], "cost": result["cost"]}, ensure_ascii=False)
    )
