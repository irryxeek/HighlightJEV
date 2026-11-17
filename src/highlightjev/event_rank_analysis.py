"""CPU-only evaluation and accounting of the frozen relative-event intervention."""

import json
import os
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import file_digest, write_json
from .event_rank import apply_comparisons
from .event_rank_experiment import ARCHIVE, BASELINE, PRIMARY, PROJECT, WEIGHTS, verify
from .full_eval import paired_cluster_interval
from .process_guard import worker_is_alive
from .query_transfer_analysis import checked_runtime, official_case_metrics
from .tg_full import verify_prior


def evaluate(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or (root / "results.json").exists():
        raise RuntimeError("CPU-only one-time evaluation after model-worker exit")
    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if any(worker_is_alive(root, e) for e in exits["exits"].values()):
        raise RuntimeError("Wait for both owned workers to exit")
    verify_prior(root)
    frozen, mechanisms, missing, used = {}, {}, [], {}
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        curves = read(root / "inputs" / key / "reference_curves.json")
        plan = read(root / "inputs" / key / "event_plan.json")
        if not (folder / "complete.json").exists():
            missing.append(key)
            curves[PRIMARY] = None
        else:
            receipt = read(folder / "complete.json")
            if receipt["status"] != "complete":
                raise ValueError("A completed case is not complete")
            for name, sha in receipt["files"].items():
                if file_digest(folder / name) != sha:
                    raise ValueError("Completed comparison artifact changed")
                used[str(folder / name)] = sha
            l1 = read(Path(row["qa_source"]) / "l1.json")
            reproduced = apply_comparisons(
                plan, read(folder / "responses.json"), l1, row["duration"], row["grid_seconds"]
            )
            if reproduced != read(folder / "ranking.json"):
                raise ValueError("Rank graph or score export differs from frozen contract")
            pred, decisions = reproduced["prediction"], reproduced["decisions"]
            curves[PRIMARY] = [c["score"] for c in pred["dense"]]
            local = pred["local"]
            for w in local:
                if (not w["is_candidate"] or w["old_score"] is None) and w["old_score"] != w["export_score"]:
                    raise ValueError("Unknown or outside-candidate scores changed")
            by_id = {w["interval"]["id"]: w for w in local}
            for event in plan["candidates"]:
                known = [by_id[i] for i in event["parent_ids"] if by_id[i]["old_score"] is not None]
                if known:
                    delta = known[0]["export_score"] - known[0]["old_score"]
                    if any(abs(w["export_score"] - w["old_score"] - delta) > 1e-10 for w in known):
                        raise ValueError("Within-event score differences changed")
            raw = Counter(str(d[k]) for d in decisions for k in ("choice_ab", "choice_ba"))
            changed = [w for w in local if w["export_score"] != w["old_score"]]
            mechanisms[key] = {
                "events": len(plan["candidates"]),
                "rankable_events": len(plan["baseline_order"]),
                "locked_all_unknown": sum(e["locked_all_unknown"] for e in plan["candidates"]),
                "pairs": len(decisions),
                "pair_states": dict(Counter(d["state"] for d in decisions)),
                "raw_choices": dict(raw),
                "cycles": reproduced["graph"]["cycles"],
                "ignored_cycle_edges": len(reproduced["graph"]["ignored_cycle_edges"]),
                "order_changed": pred["base_order"] != pred["relative_order"],
                "curve_changed": curves[PRIMARY] != curves[BASELINE],
                "changed_local_windows": len(changed),
                "changed_seconds": sum(w["interval"]["end"] - w["interval"]["start"] for w in changed),
                "candidate_seconds": sum(
                    e["interval"]["end"] - e["interval"]["start"] for e in plan["candidates"]
                ),
                "export_known_range": [
                    min(w["export_score"] for w in local if w["export_score"] is not None),
                    max(w["export_score"] for w in local if w["export_score"] is not None),
                ],
                "base_order": pred["base_order"],
                "relative_order": pred["relative_order"],
                "unknown_and_noncandidate_unchanged": True,
                "within_event_differences_unchanged": True,
            }
        frozen[key] = curves
    write_json(root / "frozen_curves.json", frozen)
    write_json(
        root / "prediction_freeze.json",
        {
            "files": used,
            "curves_sha256": file_digest(root / "frozen_curves.json"),
            "missing": missing,
            "full_denominator": {"qv": 20, "mrhisum": 20},
            "new_labels_accessed": False,
        },
    )

    binding, qv, helpers, h5py, _ = checked_runtime(root)
    qv_labels = {
        str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())
    }
    original = read(WEIGHTS / "results.json")
    per_case, summary_masks, label_checks = {}, {}, {}
    with h5py.File(binding["mr_labels"], "r") as mr_labels:
        for row in spec["cases"]:
            key, curves = row["key"], frozen[row["key"]]
            per_case[key] = official_case_metrics(row, curves, qv_labels, mr_labels, qv, helpers)
            for arm in curves:
                if arm != PRIMARY and any(
                    abs(v - original["per_case"][key][arm][m]) > 1e-8 for m, v in per_case[key][arm].items()
                ):
                    raise ValueError("An old metric did not reproduce")
            if curves[PRIMARY] is None:
                continue
            plan = read(root / "inputs" / key / "event_plan.json")
            decisions = read(root / "cases" / key / "ranking.json")["decisions"]
            if row["dataset"] == "qv":
                grades = qv.mk_gt_scores(qv_labels[str(row["qid"])])
                truth, step = grades >= 4, 2
                times = [[i * 2, min(i * 2 + 2, row["duration"])] for i in range(len(grades))]
                grade_times = times
            else:
                group = mr_labels[row["vid"]]
                gt, cps, truth_summary = (
                    np.asarray(group[k][:]) for k in ("gtscore", "change_points", "gt_summary")
                )
                hd = helpers["hd_metrics"](curves[BASELINE], gt)
                truth = np.asarray(hd["gt_binary"]["50"])[:, None]
                step = 5
                times = [[i * 5, min(i * 5 + 5, row["duration"])] for i in range(len(truth))]
                grades = gt[:, None]
                grade_times = [[i, i + 1] for i in range(len(gt))]
                masks = {
                    a: helpers["summary_metric"](curves[a], cps, truth_summary) for a in (BASELINE, PRIMARY)
                }
                old_mask = np.pad(
                    masks[BASELINE]["summary"], (0, len(gt) - masks[BASELINE]["prediction_length"])
                )
                new_mask = np.pad(
                    masks[PRIMARY]["summary"], (0, len(gt) - masks[PRIMARY]["prediction_length"])
                )
                summary_masks[key] = {
                    "changed_seconds": int(np.sum(old_mask != new_mask)),
                    "changed": bool(np.any(old_mask != new_mask)),
                    "old_selected_seconds": masks[BASELINE]["selected_seconds"],
                    "new_selected_seconds": masks[PRIMARY]["selected_seconds"],
                    "summaries": masks,
                }
            covered = np.zeros(len(times))
            means = {}
            for e in plan["candidates"]:
                t = e["interval"]
                covered += np.array([max(0.0, min(b, t["end"]) - max(a, t["start"])) for a, b in times])
                weights = np.array([max(0.0, min(b, t["end"]) - max(a, t["start"])) for a, b in grade_times])
                means[t["id"]] = (weights @ grades / weights.sum()).tolist()
            dt = np.array([b - a for a, b in times])
            if np.any(covered > dt + 1e-8):
                raise ValueError("Candidate coverage overlaps")
            recall = [
                float(covered @ truth[:, j] / (dt @ truth[:, j])) if dt @ truth[:, j] else None
                for j in range(truth.shape[1])
            ]
            diagnostic = Counter()
            order = plan["baseline_order"]
            for d in decisions:
                if not d["edge"]:
                    continue
                a, b = d["edge"]
                for ga, gb in zip(means[a], means[b], strict=True):
                    if abs(ga - gb) < 1e-12:
                        diagnostic["equal_mean_label"] += 1
                    else:
                        diagnostic["judgable_preference_annotator_pairs"] += 1
                        diagnostic["model_matches_mean_label"] += ga > gb
                        diagnostic["baseline_matches_mean_label"] += (order.index(a) < order.index(b)) == (
                            ga > gb
                        )
            label_checks[key] = {
                "candidate_positive_time_recall": recall,
                "metric_grid_seconds": step,
                "event_mean_labels": means,
                "preference_alignment": dict(diagnostic),
                "interpretation": "Mean event annotation is a diagnostic proxy, not event-order ground truth; not a new selection rule.",
            }

    summaries, paired, behavior = {}, {}, {}
    for ds in ("qv", "mrhisum"):
        rows = [r for r in spec["cases"] if r["dataset"] == ds]
        metrics = list(per_case[rows[0]["key"]][PRIMARY])
        summaries[ds] = {
            a: {m: float(np.mean([per_case[r["key"]][a][m] for r in rows])) for m in metrics}
            for a in frozen[rows[0]["key"]]
        }
        paired[ds] = {
            a: {
                m: paired_cluster_interval(
                    [per_case[r["key"]][PRIMARY][m] - per_case[r["key"]][a][m] for r in rows],
                    [r["source_video"] for r in rows],
                )
                for m in metrics
            }
            for a in summaries[ds]
            if a != PRIMARY
        }
        states, choices, align = Counter(), Counter(), Counter()
        for row in rows:
            key = row["key"]
            if key in mechanisms:
                states.update(mechanisms[key]["pair_states"])
                choices.update(mechanisms[key]["raw_choices"])
                align.update(label_checks[key]["preference_alignment"])
        behavior[ds] = {
            "full_cases": 20,
            "complete": sum(r["key"] in mechanisms for r in rows),
            "pair_states": dict(states),
            "raw_choices": dict(choices),
            "order_changed_cases": sum(
                mechanisms.get(r["key"], {}).get("order_changed", False) for r in rows
            ),
            "curve_changed_cases": sum(
                mechanisms.get(r["key"], {}).get("curve_changed", False) for r in rows
            ),
            "cases_with_cycles": sum(bool(mechanisms.get(r["key"], {}).get("cycles")) for r in rows),
            "preference_alignment": dict(align),
            "summary_changed_cases": sum(summary_masks.get(r["key"], {}).get("changed", False) for r in rows),
        }
    counts, tokens, ids, ledgers = Counter(), 0, set(), {}
    allowed = {
        q["id"]
        for row in spec["cases"]
        for q in read(root / "inputs" / row["key"] / "event_plan.json")["questions"]
    }
    for path in root.glob("shard_*/requests.jsonl"):
        ledgers[str(path)] = file_digest(path)
        for event in map(json.loads, path.read_text().splitlines()):
            counts[event["status"]] += 1
            if event["status"] == "started":
                qid = event["question"]["id"]
                if qid not in allowed or qid in ids or event["phase"] != "event_relative":
                    raise ValueError("Unplanned, repeated, or historical model call")
                ids.add(qid)
                tokens += event["input_tokens"]
    if (
        counts["started"] > spec["max_attempts"]
        or tokens > spec["max_logical_input_tokens"]
        or exits["worker_starts"] > 2
        or exits["gpu_seconds"] > 3600
    ):
        raise ValueError("Independent resource limit exceeded")
    if not missing and (
        counts["started"] != 670
        or counts["complete"] != 670
        or counts["failed"]
        or tokens != read(root / "cpu_contracts.json")["exact_total_logical_tokens"]
    ):
        raise ValueError("Completed forty-case accounting differs from frozen input contracts")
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
        "ledger_sha256": ledgers,
    }
    result = {
        "status": "complete" if not missing else "partial",
        "completed": 40 - len(missing),
        "total": 40,
        "summary": summaries,
        "paired_relative_minus": paired,
        "behavior": behavior,
        "per_case": per_case,
        "mechanisms": mechanisms,
        "candidate_and_preference_diagnostics": label_checks,
        "summary_masks": summary_masks,
        "missing": missing,
        "cost": cost,
        "limits": [
            "Fixed previously viewed QV20 (six sources) and Mr20; not a new independent full test.",
            "Old L2 event candidates are not independently validated event boundaries.",
            "Ranking export translates old local scores; it is not a new calibrated grade.",
            "HD and unchanged summary selector; no new grounding boundary predictions.",
        ],
    }
    write_json(root / "results.json", result)
    lines = [
        "# QV20 / Mr.HiSum20 事件级相对排序结果",
        "",
        f"完成 {result['completed']}/40；固定原L2事件、原全片RGB/PTS、局部五维评分及权重；仅新增事件双向相对比较。",
        "",
        "| 方法 | QV mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for a in (BASELINE, PRIMARY, "QA5_max", "QA5_mean", "TG_single"):
        q, m = summaries["qv"][a], summaries["mrhisum"][a]
        lines.append(
            f"| {a} | {q['VeryGood_mAP']:.4f} | {q['VeryGood_Hit1']:.2f} | {m['mAP50']:.4f} | {m['mAP15']:.4f} | {m['F1']:.4f} |"
        )
    lines += [
        "",
        "## 相对当前上下文加权 QA 的配对差",
        "",
        "| 数据集/指标 | 差值(pp) | 95%区间 | 升/降/平 |",
        "|---|---:|---|---|",
    ]
    for ds in paired:
        for metric, value in paired[ds][BASELINE].items():
            lo, hi = value["bootstrap_95ci_pp"]
            lines.append(
                f"| {ds}/{metric} | {value['mean_pp']:+.4f} | [{lo:+.4f}, {hi:+.4f}] | {value['improved']}/{value['worse']}/{value['unchanged']} |"
            )
    lines += [
        "",
        "QV按6个源视频、Mr按20个视频，seed42、10000次配对bootstrap；仅探索性小样本。",
        "",
        "## 比较行为",
        "",
        "```json",
        json.dumps(behavior, ensure_ascii=False, indent=2),
        "```",
        "",
        "原始选项索引：0=A胜，1=B胜，2=并列，3=不可比，4=未知，None=最高概率同分。",
        "正反方向一致胜者才建边；循环内保留旧序，其他按旧序优先的拓扑排序。未新增理由/记忆/音频/回看。",
        "全未知旧候选不追加评分，保留-1；候选外不改分；事件内部各已知窗口只作同幅平移，峰值与分差保留。",
        "导出数值是排序代理，不能作为新的0–5价值等级或概率；同一事件的均值可能改变，但不是整段同分。",
        "",
        "## 成本",
        "",
        "```json",
        json.dumps(cost, ensure_ascii=False, indent=2),
        "```",
        "",
        "旧670次TVSum、旧QA/TG与权重实验均另账，不借用旧余额。此处670次为本轮新事件相对比较。",
        "所有旧逐例指标重新用CPU复核，未重新推理；新预测在本轮读取标签前冻结。",
        f"运行目录：`{root}`。逐例比较、概率、事件排序、局部偏移和指标见归档。",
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
            "new_outputs_reproduced_from_frozen_response_and_rules": True,
            "unknown_noncandidate_scores_unchanged": True,
            "within_event_differences_unchanged": True,
            "cpu_evaluation_model_calls": 0,
            "cuda_initialized": False,
        },
    )
    write_json(
        root / "complete.json",
        {
            "status": result["status"],
            "completed": result["completed"],
            "results_sha256": file_digest(root / "results.json"),
            "report_sha256": file_digest(root / "REPORT.md"),
            "attempts": counts["started"],
            "gpu_seconds": cost["gpu_seconds"],
            "completed_predictions_rerun": 0,
        },
    )
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for path in root.rglob("*"):
        if (
            path.is_file()
            and path.suffix in (".json", ".jsonl", ".md", ".py", ".log")
            and "__pycache__" not in path.parts
        ):
            target = ARCHIVE / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    shutil.copy2(root / "REPORT.md", PROJECT / "docs/highlightjev_event_rank_qv20_mr20_results_2026-11-17.md")
    print(
        json.dumps(
            {"completed": result["completed"], "summary": summaries, "behavior": behavior, "cost": cost},
            ensure_ascii=False,
        ),
        flush=True,
    )
