"""CPU evaluation of the fixed A/B event-context scoring intervention."""

import json
import os
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from .audit_io import ledger_rows
from .campaign import read
from .contracts import DIMENSIONS, file_digest, write_json
from .event_context_experiment import ARCHIVE, PROJECT, REFERENCE, verify
from .event_context_score import ARMS, BASELINE, RELATIVE, export_arm
from .full_eval import paired_cluster_interval
from .process_guard import worker_is_alive
from .query_transfer_analysis import checked_runtime, official_case_metrics
from .tg_full import verify_prior


def completed_arm(folder, arm, expected):
    """An arm is independently durable even when the following arm or case exit fails."""
    path = folder / f"{arm}_complete.json"
    if not path.exists():
        return None
    receipt = read(path)
    if receipt["status"] != "complete" or receipt["attempts"] != expected:
        raise ValueError("Invalid arm completion")
    stats = receipt["cache_receipt"]["cache"]
    if stats["queries"] != expected or stats["misses"] != 1 or stats["hits"] != expected - 1:
        raise ValueError("Completed arm Cached contract differs")
    required = {f"{arm}_responses.json", f"{arm}_prediction.json"}
    if set(receipt["files"]) != required:
        raise ValueError("Unexpected arm artifact set")
    for name, sha in receipt["files"].items():
        if file_digest(folder / name) != sha:
            raise ValueError("Completed scoring artifact changed")
    return receipt


def behavior(plan, predictions):
    a, b = (predictions[arm] for arm in ARMS)
    aw, bw = ({w["interval"]["id"]: w for w in p["fresh_windows"]} for p in (a, b))
    counts = Counter()
    by_dimension = {}
    for d in DIMENSIONS:
        transitions = Counter()
        numeric_deltas = []
        for wid in plan["targets"]:
            x, y = aw[wid]["dimensions"][d], bw[wid]["dimensions"][d]
            transitions[f"{'U' if x['unknown'] else 'known'}_to_{'U' if y['unknown'] else 'known'}"] += 1
            if not x["unknown"] and not y["unknown"]:
                numeric_deltas.append(y["score"] - x["score"])
        by_dimension[d] = {
            "U_transitions_A_to_B": dict(transitions),
            "jointly_known": len(numeric_deltas),
            "mean_grade_delta_on_jointly_known": float(np.mean(numeric_deltas)) if numeric_deltas else None,
        }
    al, bl = ({w["interval"]["id"]: w for w in p["local"]} for p in (a, b))
    for wid in plan["targets"]:
        x, y = al[wid], bl[wid]
        counts["weighted_score_changed"] += x["score"] != y["score"]
        counts["known_weight_mass_changed"] += x["known_weight_mass"] != y["known_weight_mass"]
        counts["known_dimension_set_changed"] += x["known_dimensions"] != y["known_dimensions"]
    events = []
    for event in plan["events"]:
        ids = [wid for wid in plan["targets"] if plan["members"][wid] == event["id"]]
        common = [wid for wid in ids if al[wid]["score"] is not None and bl[wid]["score"] is not None]
        lengths = np.array([al[wid]["interval"]["end"] - al[wid]["interval"]["start"] for wid in common])
        va, vb = (np.array([p[wid]["score"] for wid in common]) for p in (al, bl))
        ma, mb = ((float(np.average(v, weights=lengths)) if len(common) else None) for v in (va, vb))
        events.append(
            event
            | {
                "windows": len(ids),
                "jointly_known_windows": len(common),
                "A_mean_jointly_known": ma,
                "B_mean_jointly_known": mb,
                "mean_delta_jointly_known": mb - ma if common else None,
                "within_event_centered_max_change": float(np.max(np.abs((vb - mb) - (va - ma))))
                if len(common) > 1
                else None,
                "peak_changed_on_jointly_known": bool(np.argmax(va) != np.argmax(vb))
                if len(common) > 1
                else None,
            }
        )
    return {
        "windows": len(plan["targets"]),
        "counts": dict(counts),
        "dimensions": by_dimension,
        "events": events,
        "curve_changed_B_vs_A": a["dense"] != b["dense"],
    }


def evaluate(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or (root / "results.json").exists():
        raise RuntimeError("One-time CPU evaluation required after worker exits")
    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if any(worker_is_alive(root, e) for e in exits["exits"].values()):
        raise RuntimeError("Owned model workers are still running")
    verify_prior(root)
    frozen, mechanisms, missing, used, responses_all = {}, {}, [], {}, {}
    allowed = {}
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        inputs = root / "inputs" / key
        plan, l1, weights = (
            read(inputs / "score_plan.json"),
            read(Path(row["qa_source"]) / "l1.json"),
            read(inputs / "weights.json"),
        )
        curves = read(inputs / "reference_curves.json")
        original_scores = read(inputs / "event_plan.json")["local_scores"]
        predictions, caches = {}, {}
        contracts = read(inputs / "contracts.json")
        for arm in ARMS:
            for e in plan["entries"][arm]:
                q = e["question"]
                allowed[q["id"]] = (arm, q, contracts[q["id"]]["input_tokens"])
            receipt_path = folder / f"{arm}_complete.json"
            receipt = completed_arm(folder, arm, len(plan["entries"][arm]))
            if receipt is None:
                missing.append({"key": key, "arm": arm})
                curves[arm] = None
                continue
            caches[arm] = receipt["cache_receipt"]
            used[str(receipt_path)] = file_digest(receipt_path)
            for name, sha in receipt["files"].items():
                used[str(folder / name)] = sha
            responses = read(folder / f"{arm}_responses.json")
            pred = export_arm(plan, arm, responses, l1, weights, row["duration"], row["grid_seconds"])
            if pred != read(folder / f"{arm}_prediction.json"):
                raise ValueError("Scores do not reproduce from frozen raw responses")
            for w in pred["local"]:
                if not w["rescored"] and w["score"] != original_scores[w["interval"]["id"]]:
                    raise ValueError("Outside-candidate score changed")
            predictions[arm] = pred
            curves[arm] = [c["score"] for c in pred["dense"]]
            responses_all.update(responses)
        if len(predictions) == 2:
            if (
                caches[ARMS[0]]["feature_id"] != caches[ARMS[1]]["feature_id"]
                or caches[ARMS[0]]["prefix_sha256"] != caches[ARMS[1]]["prefix_sha256"]
            ):
                raise ValueError("Visual features differ between arms")
            mechanisms[key] = behavior(plan, predictions)
        frozen[key] = curves
    write_json(root / "frozen_curves.json", frozen)
    write_json(
        root / "prediction_freeze.json",
        {
            "files": used,
            "missing": missing,
            "curves_sha256": file_digest(root / "frozen_curves.json"),
            "labels_accessed": False,
            "full_denominator": {"qv": 20, "mrhisum": 20},
        },
    )

    counts, tokens, ids, terminals, ledgers = Counter(), 0, set(), {}, {}
    counts_per_arm = {a: Counter() for a in ARMS}
    torn_tails = []
    for path in root.glob("shard_*/requests.jsonl"):
        ledgers[str(path)] = file_digest(path)
        events, torn = ledger_rows(path)
        if torn:
            torn_tails.append(torn)
        for event in events:
            qid, status = event["question"]["id"], event["status"]
            if (
                qid not in allowed
                or allowed[qid] != (event["phase"], event["question"], event["input_tokens"])
                or status not in ("started", "complete", "failed")
            ):
                raise ValueError("Unplanned or modified experiment call")
            counts[status] += 1
            counts_per_arm[event["phase"]][status] += 1
            if status == "started":
                if qid in ids:
                    raise ValueError("Repeated question")
                ids.add(qid)
                tokens += event["input_tokens"]
            else:
                if qid not in ids or qid in terminals:
                    raise ValueError("Invalid model ledger terminal")
                terminals[qid] = status
                if (
                    status == "complete"
                    and qid in responses_all
                    and event["probabilities"] != responses_all[qid]
                ):
                    raise ValueError("Saved responses do not match actual model ledger")
    if not set(responses_all) <= {qid for qid, status in terminals.items() if status == "complete"}:
        raise ValueError("Scored response has no unique successful model ledger terminal")
    if (
        counts["started"] > spec["max_attempts"]
        or tokens > spec["max_logical_input_tokens"]
        or exits["worker_starts"] > 2
        or exits["gpu_seconds"] > 3600
    ):
        raise ValueError("Independent resource cap exceeded")
    if not missing and (
        counts["complete"] != 2760
        or counts["started"] != 2760
        or counts["failed"]
        or torn_tails
        or tokens != read(root / "cpu_contracts.json")["exact_total_logical_tokens"]
        or set(responses_all) != ids
    ):
        raise ValueError("Complete-pilot accounting differs from frozen question contracts")

    binding, qv, helpers, h5py, _ = checked_runtime(root)
    qv_labels = {
        str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())
    }
    old_metrics = read(REFERENCE / "results.json")["per_case"]
    per_case, masks = {}, {}
    with h5py.File(binding["mr_labels"], "r") as mr_labels:
        for row in spec["cases"]:
            key, curves = row["key"], frozen[row["key"]]
            scores = official_case_metrics(row, curves, qv_labels, mr_labels, qv, helpers)
            for arm in curves:
                if arm not in ARMS and any(
                    abs(v - old_metrics[key][arm][m]) > 1e-8 for m, v in scores[arm].items()
                ):
                    raise ValueError("Old metric does not reproduce: " + key + ":" + arm)
            per_case[key] = scores
            if row["dataset"] == "mrhisum" and key in mechanisms:
                group = mr_labels[row["vid"]]
                cps, gt = np.asarray(group["change_points"][:]), np.asarray(group["gt_summary"][:])
                values = {arm: helpers["summary_metric"](curves[arm], cps, gt) for arm in ARMS}
                padded = [
                    np.pad(values[arm]["summary"], (0, row["duration"] - values[arm]["prediction_length"]))
                    for arm in ARMS
                ]
                masks[key] = {
                    "changed_seconds": int(np.sum(padded[0] != padded[1])),
                    "summary_changed": bool(np.any(padded[0] != padded[1])),
                    "arms": values,
                }
    summary, paired, diagnostics, examples = {}, {}, {}, {}
    for ds in ("qv", "mrhisum"):
        rows = [r for r in spec["cases"] if r["dataset"] == ds]
        keys = [r["key"] for r in rows]
        metrics = list(per_case[keys[0]][ARMS[0]])
        summary[ds] = {
            a: {m: float(np.mean([per_case[k][a][m] for k in keys])) for m in metrics}
            for a in frozen[keys[0]]
        }
        paired[ds] = {
            a: {
                m: paired_cluster_interval(
                    [per_case[k][ARMS[1]][m] - per_case[k][a][m] for k in keys],
                    [r["source_video"] for r in rows],
                )
                for m in metrics
            }
            for a in (ARMS[0], BASELINE, RELATIVE)
        }
        valid = [mechanisms[k] for k in keys if k in mechanisms]
        transitions = {
            d: dict(sum((Counter(x["dimensions"][d]["U_transitions_A_to_B"]) for x in valid), Counter()))
            for d in DIMENSIONS
        }
        events = [e for x in valid for e in x["events"]]
        diagnostics[ds] = {
            "complete_pairs": len(valid),
            "full_cases": 20,
            "complete_arms": {a: sum(frozen[k][a] is not None for k in keys) for a in ARMS},
            "curve_changed_cases": sum(x["curve_changed_B_vs_A"] for x in valid),
            "windows": sum(x["windows"] for x in valid),
            "counts": dict(sum((Counter(x["counts"]) for x in valid), Counter())),
            "U_transitions_by_dimension": transitions,
            "multiwindow_joint_known_events": sum(
                e["within_event_centered_max_change"] is not None for e in events
            ),
            "within_event_shape_changed": sum(
                e["within_event_centered_max_change"] is not None
                and e["within_event_centered_max_change"] > 1e-8
                for e in events
            ),
            "event_peak_changed": sum(e["peak_changed_on_jointly_known"] is True for e in events),
            "summary_changed_cases": sum(masks.get(k, {}).get("summary_changed", False) for k in keys),
        }
        metric = "VeryGood_mAP" if ds == "qv" else "mAP50"
        ordered = sorted(
            [r for r in rows if r["key"] in mechanisms],
            key=lambda r: (
                per_case[r["key"]][ARMS[1]][metric] - per_case[r["key"]][ARMS[0]][metric],
                r["key"],
            ),
        )
        examples[ds] = [
            {
                "key": r["key"],
                "query": r["query_condition"],
                "A": per_case[r["key"]][ARMS[0]],
                "B": per_case[r["key"]][ARMS[1]],
                "delta_primary_pp": per_case[r["key"]][ARMS[1]][metric] - per_case[r["key"]][ARMS[0]][metric],
            }
            for r in ordered[:2] + ordered[-2:]
        ]
    cost = {
        "attempts": counts["started"],
        "successes": counts["complete"],
        "failed": counts["failed"],
        "unresolved": counts["started"] - counts["complete"] - counts["failed"],
        "logical_input_tokens": tokens,
        "generated_tokens": 0,
        "gpu_seconds": exits["gpu_seconds"],
        "worker_starts": exits["worker_starts"],
        "retries": 0,
        "old_predictions_rerun": 0,
        "counts_per_arm": {k: dict(v) for k, v in counts_per_arm.items()},
        "ledger_sha256": ledgers,
        "torn_ledger_tails": torn_tails,
    }
    complete = sum(all(frozen[r["key"]][a] is not None for a in ARMS) for r in spec["cases"])
    result = {
        "status": "complete" if complete == 40 else "partial",
        "completed": complete,
        "total": 40,
        "summary": summary,
        "paired_B_minus": paired,
        "diagnostics": diagnostics,
        "per_case": per_case,
        "mechanisms": mechanisms,
        "summary_masks": masks,
        "posthoc_examples": examples,
        "missing": missing,
        "cost": cost,
        "quality_comparison_valid": not missing and not torn_tails and not counts["failed"],
    }
    write_json(root / "results.json", result)
    lines = [
        "# 事件偏好上下文条件化评分：QV20 / Mr.HiSum20 结果",
        "",
        "## Material Passport",
        "",
        "- Origin Skill: academic-research-suite / experiment-agent",
        "- Origin Mode: run",
        "- Origin Date: 2026-11-17",
        "- Verification Status: ANALYZED（冻结响应CPU复算与技术合同核验；未进行重复模型实验）",
        "- Version Label: EVENT_CONTEXT_SCORE_QV20_MR20_20261117_V1",
        "",
        "## 执行与主要结果",
        "",
        f"完成配对 {complete}/40。固定旧178事件、276个3秒父窗口；原视频像素/PTS、query、五维等级、视频级权重、评价与选片器不变。",
        "A提供事件范围/目标归属；B只额外提供冻结的偏好及未确定关系。两组均真正重新评分，不再平移旧分数。",
        "存在技术缺失，零分进入完整分母，B−A混合了运行失败与模型差异，不能作为模型质量结论。"
        if missing
        else "所有配对条件完整，无技术失败记零项。",
        "",
        "| 方法 | QV mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for arm in (BASELINE, RELATIVE, *ARMS, "QA5_max", "QA5_mean", "TG_single"):
        q, m = summary["qv"][arm], summary["mrhisum"][arm]
        lines.append(
            f"| {arm} | {q['VeryGood_mAP']:.4f} | {q['VeryGood_Hit1']:.2f} | {m['mAP50']:.4f} | {m['mAP15']:.4f} | {m['F1']:.4f} |"
        )
    lines += [
        "",
        "## 主要配对差：B−A",
        "",
        "| 数据集/指标 | 差值(pp) | 95%源视频配对区间 | 升/降/平 |",
        "|---|---:|---|---|",
    ]
    for ds in paired:
        for metric, value in paired[ds][ARMS[0]].items():
            lo, hi = value["bootstrap_95ci_pp"]
            lines.append(
                f"| {ds}/{metric} | {value['mean_pp']:+.4f} | [{lo:+.4f}, {hi:+.4f}] | {value['improved']}/{value['worse']}/{value['unchanged']} |"
            )
    lines += ["", "## 机制检查", ""]
    for ds, diag in diagnostics.items():
        transitions = sum((Counter(v) for v in diag["U_transitions_by_dimension"].values()), Counter())
        lines.append(
            f"- {ds}：{diag['curve_changed_cases']}/20曲线变化；{diag['counts'].get('known_weight_mass_changed', 0)}/{diag['windows']}窗口的有效权重质量变化；U→known {transitions['U_to_known']}，known→U {transitions['known_to_U']}。"
        )
        lines.append(
            f"  同时已知且含多个父窗口的{diag['multiwindow_joint_known_events']}个事件中，{diag['within_event_shape_changed']}个中心化形状变化，{diag['event_peak_changed']}个峰值位置变化；摘要掩码变化{diag['summary_changed_cases']}条。这些变化本身不证明定位更准。"
        )
    lines += ["", "## 具体案例（全结果完成后的描述性抽查）", ""]
    for ds, selected in examples.items():
        for case in selected:
            lines.append(
                f"- {ds} `{case['key']}`：主mAP B−A {case['delta_primary_pp']:+.4f} pp；query={case['query']!r}。完整局部分数、U转换、事件形状及摘要掩码见results.json，不作为后续选样规则。"
            )
    lines += [
        "",
        "## 成本与核验",
        "",
        f"独立新增 {cost['attempts']}/2760 次尝试，成功{cost['successes']}、失败{cost['failed']}、零重试；逻辑输入{tokens:,} token，生成0 token。",
        f"{cost['worker_starts']}个worker累计生命周期{cost['gpu_seconds']:.3f}秒（{cost['gpu_seconds'] / 3600:.4f} GPUh）。逻辑token每题重复计入共享视觉prefix，不等同实际重复计算量。",
        "原670次比较、原L1、视频级权重与TG没有重新推理；旧源哈希保全，候选外3秒窗逐值不变，所有旧逐例指标复现。独立新预算不占任何旧余额。",
        "",
        "## 可以与不能得出的结论",
        "",
        "主效应回答固定候选上“显式偏好摘要是否影响重评分及最终指标”。B文本更长，注意力分布也变化，不能区分偏好语义与提示长度的全部作用。",
        "候选由旧L1生成，且候选外仍用旧分数，不能称为完整的先事件排序再全片评分，也不能证明候选召回提高。",
        "评分仍读取全片官方Cached视觉前缀；显式传的是旧比较摘要，没有传承旧语言模型隐状态。原权重固定，但U改变会重新归一化有效维度，须与数值判断改变区分。",
        "本轮QV20只有6个源视频，Mr为20个视频；样本已在前轮查看，小样本区间不是全量保证。主mAP之外为探索性诊断，不以单个正案例下总体结论。",
        "没有新增边界修正、音频、回看、记忆生成或价值标准；没有自动扩到全量。",
        "",
        f"运行目录：`{root}`。源码、提示原文、概率、账本及合同归档于 `{ARCHIVE}`。",
    ]
    (root / "REPORT.md").write_text("\n".join(lines) + "\n")
    verify_prior(root)
    if helpers["torch"].cuda.is_initialized():
        raise ValueError("CPU evaluation initialized CUDA")
    write_json(
        root / "verification_receipt.json",
        {
            "old_sources_unchanged": True,
            "old_metrics_reproduced": True,
            "new_outputs_reproduced_from_raw_responses": True,
            "outside_candidate_local_scores_unchanged": True,
            "same_original_input_and_video_prefix": True,
            "cpu_evaluation_model_calls": 0,
            "cuda_initialized": False,
        },
    )
    write_json(
        root / "complete.json",
        {
            "status": result["status"],
            "completed": complete,
            "results_sha256": file_digest(root / "results.json"),
            "report_sha256": file_digest(root / "REPORT.md"),
            "attempts": counts["started"],
            "gpu_seconds": cost["gpu_seconds"],
            "completed_predictions_rerun": 0,
        },
    )
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for p in root.rglob("*"):
        if (
            p.is_file()
            and p.suffix in (".json", ".jsonl", ".md", ".py", ".log", ".yaml")
            and "__pycache__" not in p.parts
        ):
            target = ARCHIVE / p.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
    shutil.copy2(
        root / "REPORT.md", PROJECT / "docs/highlightjev_event_context_qv20_mr20_results_2026-11-17.md"
    )
    print(json.dumps({"summary": summary, "paired": paired, "cost": cost}, ensure_ascii=False), flush=True)
