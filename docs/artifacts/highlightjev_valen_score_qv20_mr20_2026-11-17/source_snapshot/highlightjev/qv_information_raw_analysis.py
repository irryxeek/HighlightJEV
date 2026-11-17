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
    from .tg_qv_information_raw import (
        ARCHIVE,
        FORMATTED_ROOT,
        NEW_ARMS,
        OLD_ARMS,
        REPORT,
        VERSION,
        questions,
        verify,
    )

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
        previous = read(FORMATTED_ROOT / "cases" / key / "dense.json")
        for arm, stored in (
            ("formatted_control", "query_control"),
            ("formatted_information", "information_keyfacts"),
        ):
            curves[arm] = validate_dense(previous[stored], row["annotation_duration"], row["grid_seconds"])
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
    previous_result = read(FORMATTED_ROOT / "results.json")
    for row in spec["cases"]:
        key = row["key"]
        per_case[key] = official_case_metrics(row, predictions[key], labels, None, qv, helpers)
        verify_old_metrics(root, key, per_case[key])
        for arm, stored in (
            ("formatted_control", "query_control"),
            ("formatted_information", "information_keyfacts"),
        ):
            for metric, value in per_case[key][arm].items():
                if abs(value - previous_result["per_case"][key][stored][metric]) > 1e-8:
                    raise ValueError("Completed forty-query output did not reproduce")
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
        ("information_rawquery", "TG_single"),
        ("information_rawquery", "formatted_information"),
        ("information_rawquery", "information"),
        ("formatted_information", "formatted_control"),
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
    if len(started) > 20 or tokens > spec["max_logical_input_tokens"] or exits["gpu_seconds"] > 1200:
        raise ValueError("Independent budget exceeded")
    if not missing and (
        len(completed) != 20
        or started != set(expected)
        or tokens != read(root / "cpu_contracts.json")["exact_total_logical_tokens"]
    ):
        raise ValueError("Complete ledger differs from frozen twenty queries")
    info = summary["information_rawquery"]["VeryGood_mAP"]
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
            "point_estimate_above_formatted_information": info
            > summary["formatted_information"]["VeryGood_mAP"] + 1e-8,
            "both_paired_CIs_above_zero": all(
                paired["information_rawquery_minus_" + a]["VeryGood_mAP"]["bootstrap_95ci_pp"][0] > 0
                for a in ("TG_single", "formatted_information")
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
        "TG_single": "原query（无价值句）",
        "information": "原M2/M4信息维（旧参考）",
        "formatted_control": "任务重述（无价值句）",
        "formatted_information": "任务重述＋信息价值句",
        "information_rawquery": "原query＋同一信息价值句",
    }
    lines = [
        "# QV20：保留原query的单信息维补充试验",
        "",
        f"补齐任务表达×信息价值的四格对照，完成{result['completed']}/20条；本轮仅新增20次TG，其他条件直接复用。",
        "",
        "| 条件 | VeryGood mAP | Hit@1 |",
        "|---|---:|---:|",
    ]
    for arm in arms:
        lines.append(
            f"| {names[arm]} | {summary[arm]['VeryGood_mAP']:.4f} | {summary[arm]['VeryGood_Hit1']:.2f} |"
        )
    lines += [
        "",
        "## 配对结果",
        "",
        "| 对比 | mAP差值pp | 95%源视频聚类区间 | 升/降/平 |",
        "|---|---:|---|---|",
    ]
    for name, values in paired.items():
        value = values["VeryGood_mAP"]
        lo, hi = value["bootstrap_95ci_pp"]
        lines.append(
            f"| {name} | {value['mean_pp']:+.4f} | [{lo:+.4f}, {hi:+.4f}] | {value['improved']}/{value['worse']}/{value['unchanged']} |"
        )
    lines += [
        "",
        "## 门槛与边界",
        "",
        f"`{json.dumps(result['gates'], ensure_ascii=False)}`。",
        "本轮是在已看到前40次结果后提出的补充开发试验；同一信息句逐字固定，没有根据个例修改规则。",
        "原query对照直接复用；新条件仅将同一信息价值句接在原文后，不加任务重述前缀或额外视觉限制后缀。",
        "任务表达因子包含重述前缀、引用格式和视觉限制句，不能进一步将其拆成纯长度或某个词的因果作用。",
        "旧20条来自6条源视频，完整分母不变，bootstrap按源视频聚类；点估计超过基线仍需独立未见源视频验证。",
        "信息价值定义不同于原M2/M4；本轮仍仅视觉TG，不混入QA、融合、上下文权重、音频或新采样。",
        "前40次结果、失败历史和成本完整保留，本轮20次独立记账，没有将旧额度重置或重跑旧预测。",
        "",
        "## 成本",
        "",
        f"新增TG {len(started)}/20次，成功{len(completed)}；逻辑输入token {tokens:,}，生成token0；GPU生命周期{exits['gpu_seconds']:.6f}秒，{exits['worker_starts']}个worker，零重试。",
        f"运行：`{root}`。Mr.HiSum已有结果维66.7594相对单query64.6667的mAP50直接复用，本轮新增Mr.HiSum调用0。未推送。",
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
