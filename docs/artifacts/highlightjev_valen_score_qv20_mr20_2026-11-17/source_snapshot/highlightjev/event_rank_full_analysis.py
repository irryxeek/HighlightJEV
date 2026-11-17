"""Full denominator CPU evaluation after bounded event workers exit."""

import csv
import json
import os
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from .audit_io import ledger_rows
from .campaign import read
from .contracts import file_digest, write_json
from .event_rank import apply_comparisons
from .event_rank_full import ARCHIVE, BASELINE, PILOT, PRIMARY, REPORT, WEIGHTS, verify
from .event_rank_full_core import annotated_curve, assemble_events, guarded_result, identity_plan
from .full_eval import paired_cluster_interval
from .process_guard import worker_is_alive
from .query_transfer_analysis import checked_runtime, official_case_metrics
from .tg_full import verify_prior


def account_ledgers(root, rows, expected_ids, complete):
    """Keep durable reservations on interruption, rejecting corrupt or duplicate events."""
    counts, phases, tokens, seen, ledgers, torn_tails = Counter(), Counter(), 0, set(), {}, []
    rowmap = {r["key"]: r for r in rows}
    for path in sorted(root.glob("shard_*/requests.jsonl")):
        ledgers[str(path)] = file_digest(path)
        events, torn = ledger_rows(path)
        if torn:
            torn_tails.append(torn)
        starts, ended = {}, set()
        for e in events:
            status, attempt = e["status"], e["attempt"]
            if status == "started":
                qid, phase = e["question"]["id"], e["phase"]
                parts = qid.split(":")
                key = parts[0] if phase == "event_merge" else parts[1] if len(parts) > 1 else None
                if (phase not in ("event_merge", "event_relative") or qid in seen
                        or key not in rowmap or rowmap[key]["reuse_event"]):
                    raise ValueError("Repeated, old or unexpected inference")
                if attempt != len(starts) + 1 or type(attempt) is not int:
                    raise ValueError("Non-contiguous or repeated attempt")
                if complete and expected_ids.get(qid) != phase:
                    raise ValueError("Unexpected complete question")
                starts[attempt] = e
                seen.add(qid)
                phases[phase] += 1
                tokens += e["input_tokens"]
            elif status in {"complete", "failed"}:
                if attempt not in starts or attempt in ended:
                    raise ValueError("Uncharged or repeated completion")
                if any(e[k] != starts[attempt][k] for k in ("question", "phase", "input_tokens")):
                    raise ValueError("Completion changes charged input")
                ended.add(attempt)
            else:
                raise ValueError("Unknown ledger state")
            counts[status] += 1
    return counts, phases, tokens, ledgers, torn_tails


def evaluate(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or (root / "results.json").exists():
        raise RuntimeError("CPU-only evaluation, once, after worker exit")
    spec = verify(root)
    exits = read(root / "all_workers_exited.json")
    verify_prior(root)
    if any(worker_is_alive(root, e) for e in exits["exits"].values()):
        raise ValueError("An owned model worker is still active")
    old = read(WEIGHTS / "results.json")
    small = read(PILOT / "results.json")
    predicted, behavior, missing, used = {}, {}, [], {}
    expected_ids = {}
    expected_counts = Counter()
    for row in spec["cases"]:
        key = row["key"]
        out = root / "cases" / key
        inp = root / "inputs" / key
        if not (out / "complete.json").exists():
            predicted[key] = None
            missing.append(key)
            continue
        done = read(out / "complete.json")
        if done["status"] != "complete":
            raise ValueError("Invalid completed status")
        for name, h in done["files"].items():
            if file_digest(out / name) != h:
                raise ValueError("Completed artifact changed")
            used[str(out / name)] = h
        plan = read(out / "event_plan.json")
        l1 = read(Path(row["qa_source"]) / "l1.json")
        responses = read(out / "responses.json")
        saved = read(out / "ranking.json")
        if row["reuse_event"]:
            result = apply_comparisons(plan, responses, l1, row["duration"], row["grid_seconds"])
            if result != saved:
                raise ValueError("Completed pilot prediction changed")
            guard = False
            new_calls = 0
        else:
            structure = assemble_events(read(inp / "merge_plan.json"), read(out / "merge_responses.json"))
            if structure != read(out / "event_structure.json"):
                raise ValueError("Event merger changed")
            ref = read(inp / "reference_curves.json")[BASELINE]
            if identity_plan(row, l1, structure, read(inp / "local_scores.json"), ref) != plan:
                raise ValueError("Frozen event structure or scores changed")
            frozen = read(out / "events_frozen_before_comparison.json")
            if (
                file_digest(out / "event_plan.json") != frozen["event_plan_sha256"]
                or file_digest(out / "comparison_contracts.json") != frozen["contracts_sha256"]
            ):
                raise ValueError("Post-merge event freeze changed")
            result = guarded_result(plan, responses, l1, row)
            if result != saved:
                raise ValueError("Relative ordering or guarded export changed")
            guard = result["export_guard"]["triggered"]
            new_calls = len(responses) + len(read(out / "merge_responses.json"))
            if new_calls != done["new_attempts"]:
                raise ValueError("Case count differs")
            for x in read(inp / "merge_plan.json")["questions"]:
                expected_ids[x["question"]["id"]] = "event_merge"
            for q in plan["questions"]:
                expected_ids[q["id"]] = "event_relative"
            expected_counts["event_merge"] += len(read(out / "merge_responses.json"))
            expected_counts["event_relative"] += len(responses)
        p = result["prediction"]
        local = p["local"]
        curve = annotated_curve(p, row)
        original = read(inp / "reference_curves.json")[BASELINE]
        if len(curve) != len(original):
            raise ValueError("Native evaluation extent changed")
        for w in local:
            if (not w["is_candidate"] or w["old_score"] is None) and w["old_score"] != w["export_score"]:
                raise ValueError("Unknown or noncandidate score changed")
        by_id = {w["interval"]["id"]: w for w in local}
        for e in plan["candidates"]:
            known = [by_id[i] for i in e["parent_ids"] if by_id[i]["old_score"] is not None]
            if known:
                delta = known[0]["export_score"] - known[0]["old_score"]
                if any(abs(w["export_score"] - w["old_score"] - delta) > 1e-10 for w in known):
                    raise ValueError("Within-event differences changed")
        predicted[key] = curve
        behavior[key] = {
            "events": len(plan["candidates"]),
            "rankable": len(plan["baseline_order"]),
            "pairs": len(result["decisions"]),
            "pair_states": dict(Counter(d["state"] for d in result["decisions"])),
            "raw_choices": dict(
                Counter(str(d[k]) for d in result["decisions"] for k in ("choice_ab", "choice_ba"))
            ),
            "proposed_order_changed": result["graph"]["order"] != plan["baseline_order"],
            "export_order_changed": p["relative_order"] != p["base_order"],
            "curve_changed": curve != original,
            "cycles": result["graph"]["cycles"],
            "guard_triggered": guard,
            "reused": row["reuse_event"],
            "new_attempts": new_calls,
        }
    write_json(root / "frozen_curves.json", predicted)
    write_json(
        root / "prediction_freeze.json",
        {
            "curves_sha256": file_digest(root / "frozen_curves.json"),
            "files": used,
            "missing": missing,
            "full_denominators": {"qv": 1550, "mrhisum": 1888},
            "labels_accessed": False,
        },
    )
    binding, qv, helpers, h5py, _ = checked_runtime(root)
    labels = {str(x["qid"]): x for x in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())}
    metrics = {}
    mask_changes = {}
    with h5py.File(binding["mr_labels"], "r") as mr:
        for index, row in enumerate(spec["cases"], 1):
            key = row["key"]
            curves = read(root / "inputs" / key / "reference_curves.json") | {PRIMARY: predicted[key]}
            metrics[key] = official_case_metrics(row, curves, labels, mr, qv, helpers)
            for arm in curves:
                target = (
                    small["per_case"][key][arm]
                    if arm == PRIMARY and row["reuse_event"]
                    else old["per_case"][key].get(arm)
                )
                if target is not None and any(
                    abs(v - target[m]) > 1e-8 for m, v in metrics[key][arm].items()
                ):
                    raise ValueError("Old metrics do not reproduce: " + key)
            if row["dataset"] == "mrhisum" and predicted[key] is not None:
                g = mr[row["vid"]]
                cps = g["change_points"][:]
                truth = g["gt_summary"][:]
                masks = {
                    arm: helpers["summary_metric"](curves[arm], cps, truth) for arm in (BASELINE, PRIMARY)
                }
                a, b = masks[BASELINE], masks[PRIMARY]
                mask_changes[key] = {
                    "changed_seconds": sum(x != y for x, y in zip(a["summary"], b["summary"], strict=True)),
                    "old_selected_seconds": a["selected_seconds"],
                    "new_selected_seconds": b["selected_seconds"],
                }
            if index % 500 == 0:
                print("Evaluated", index, "/3438", flush=True)

    def summarize(rows):
        if not rows:
            return {}
        names = list(metrics[rows[0]["key"]][PRIMARY])
        arms = list(metrics[rows[0]["key"]])
        summary = {
            a: {m: float(np.mean([metrics[r["key"]][a][m] for r in rows])) for m in names} for a in arms
        }
        paired = {
            a: {
                m: paired_cluster_interval(
                    [metrics[r["key"]][PRIMARY][m] - metrics[r["key"]][a][m] for r in rows],
                    [r["source_video"] for r in rows],
                )
                for m in names
            }
            for a in arms
            if a != PRIMARY
        }
        states, choices = Counter(), Counter()
        for r in rows:
            states.update(behavior.get(r["key"], {}).get("pair_states", {}))
            choices.update(behavior.get(r["key"], {}).get("raw_choices", {}))
        return {
            "n": len(rows),
            "complete": sum(predicted[r["key"]] is not None for r in rows),
            "summary": summary,
            "paired": paired,
            "behavior": {
                "pair_states": dict(states),
                "raw_choices": dict(choices),
                "curve_changed": sum(behavior.get(r["key"], {}).get("curve_changed", False) for r in rows),
                "export_guard": sum(behavior.get(r["key"], {}).get("guard_triggered", False) for r in rows),
                "summary_changed": sum(
                    mask_changes.get(r["key"], {}).get("changed_seconds", 0) > 0 for r in rows
                ),
            },
        }

    groups = {}
    for ds in ("qv", "mrhisum"):
        rows = [r for r in spec["cases"] if r["dataset"] == ds]
        groups[ds] = {
            "full": summarize(rows),
            "new_only": summarize([r for r in rows if not r["reuse_event"]]),
            "reused_pilot": summarize([r for r in rows if r["reuse_event"]]),
        }
    counts, phases, tokens, ledgers, torn_tails = account_ledgers(root, spec["cases"], expected_ids, not missing)
    if (
        counts["started"] > spec["max_attempts"]
        or tokens > spec["max_logical_input_tokens"]
        or exits["gpu_seconds"] > spec["max_gpu_seconds"]
    ):
        raise ValueError("Independent full budget exceeded")
    if not missing and (
        counts["started"] != counts["complete"] or counts["failed"] or torn_tails or phases != expected_counts
    ):
        raise ValueError("Complete call counts differ from frozen candidates")
    cost = {
        "attempts": counts["started"],
        "successes": counts["complete"],
        "failed": counts["failed"],
        "unresolved": counts["started"] - counts["complete"] - counts["failed"],
        "phases": dict(phases),
        "logical_input_tokens": tokens,
        "generated_tokens": 0,
        "gpu_seconds": exits["gpu_seconds"],
        "worker_starts": exits["worker_starts"],
        "retries": 0,
        "old_calls_rerun": 0,
        "reused_pilot_calls_separate": 670,
        "ledgers_sha256": ledgers,
        "torn_ledger_tails": torn_tails,
    }
    verify_prior(root)
    result = {
        "status": "complete" if not missing else "partial",
        "completed": 3438 - len(missing),
        "total": 3438,
        "reused": 40,
        "groups": groups,
        "per_case": metrics,
        "behavior": behavior,
        "summary_mask_changes": mask_changes,
        "cost": cost,
        "missing": missing,
        "old_sources_unchanged": True,
        "original_metrics_reproduced": True,
        "official_mr_test": 2000,
        "unavailable_mr": 112,
        "limitations": [
            "Same previously viewed QV validation and available Mr test; not a fresh held-out test.",
            "Event construction is new only outside the fixed pilot; no new absolute event scores.",
            "Actual known<=-1 export guard retains entire baseline curve without removing a case.",
            "HD and same KTS15% summary selector; no new grounding boundaries.",
        ],
    }
    write_json(root / "results.json", result)
    with (root / "per_case_metrics.csv").open("x") as f:
        w = csv.writer(f)
        w.writerow(["key", "dataset", "reused", "arm", "metric", "value"])
        for row in spec["cases"]:
            for arm, mm in metrics[row["key"]].items():
                for m, v in mm.items():
                    w.writerow([row["key"], row["dataset"], row["reuse_event"], arm, m, v])
    lines = [
        "# 事件级相对排序全量测评",
        "",
        f"完成 {result['completed']}/3438；旧40条复用，新3398条只补事件合并与相对比较。",
        "QV完整val1550；Mr.HiSum为可用test1888/官方2000，112条视频未补齐。原QA/TG/权重/原帧及选片器不变。",
        "",
    ]
    for subset in ("full", "new_only", "reused_pilot"):
        q = groups["qv"][subset]
        m = groups["mrhisum"][subset]
        lines += [
            f"## {subset}：QV {q['n']} / Mr {m['n']}",
            "",
            "| 方法 | QV mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for arm in (BASELINE, PRIMARY, "QA5_max", "QA5_mean", "TG_single"):
            x, y = q["summary"][arm], m["summary"][arm]
            lines.append(
                f"| {arm} | {x['VeryGood_mAP']:.4f} | {x['VeryGood_Hit1']:.4f} | {y['mAP50']:.4f} | {y['mAP15']:.4f} | {y['F1']:.4f} |"
            )
        lines += ["", "| 相对加权QA | 差值pp | 95%配对区间 | 升/降/平 |", "|---|---:|---|---|"]
        for ds in ("qv", "mrhisum"):
            for metric, v in groups[ds][subset]["paired"][BASELINE].items():
                lo, hi = v["bootstrap_95ci_pp"]
                lines.append(
                    f"| {ds}/{metric} | {v['mean_pp']:+.4f} | [{lo:+.4f}, {hi:+.4f}] | {v['improved']}/{v['worse']}/{v['unchanged']} |"
                )
        lines += [
            "",
            "```json",
            json.dumps({ds: groups[ds][subset]["behavior"] for ds in groups}, ensure_ascii=False, indent=2),
            "```",
            "",
        ]
    lines += [
        "## 执行与解释",
        "",
        "每个新样本先按冻结旧规则构建事件，保存事件和全部比较题，再开始相对排序。合并阶段与排序阶段使用独立的官方Cached上下文，视觉特征在该视频内复用。",
        "事件内原分差、未知和候选外值保留；整体排名偏移不是新0–5等级。实际导出触及未知底分时整条保留旧曲线；次数见上表。",
        "新技术失败或未尝试项记0指标，保留完整分母。配对bootstrap按源视频，seed42/10000次；没有根据GT重选候选或权重。",
        "本轮没有重跑L1、旧40条合并/比较、全局权重或TG，也未生成理由、音频和回看。",
        "",
        "```json",
        json.dumps(cost, ensure_ascii=False, indent=2),
        "```",
        "",
        f"完整产物：`{root}`。",
    ]
    (root / "REPORT.md").write_text("\n".join(lines) + "\n")
    if helpers["torch"].cuda.is_initialized():
        raise ValueError("CPU evaluation used CUDA")
    write_json(
        root / "complete.json",
        {
            "status": result["status"],
            "completed": result["completed"],
            "results_sha256": file_digest(root / "results.json"),
            "report_sha256": file_digest(root / "REPORT.md"),
            "attempts": cost["attempts"],
            "gpu_seconds": cost["gpu_seconds"],
            "old_calls_rerun": 0,
        },
    )
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    names = [
        "scope.json",
        "cpu_contracts.json",
        "cpu_review.json",
        "preparation.json",
        "preflight.json",
        "results.json",
        "complete.json",
        "PROTOCOL.md",
        "REPORT.md",
        "all_workers_exited.json",
        "per_case_metrics.csv",
        "cpu_tests.log",
        "cpu_lint.log",
    ]
    for name in names:
        shutil.copy2(root / name, ARCHIVE / name)
    shutil.copytree(
        root / "source_snapshot",
        ARCHIVE / "source_snapshot",
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    write_json(
        ARCHIVE / "raw_artifacts.json",
        {
            "root": str(root),
            "ledger_sha256": ledgers,
            "note": "Full raw per-question and per-case records retained on SSD; this archive contains compact results and immutable source.",
        },
    )
    shutil.copy2(root / "REPORT.md", REPORT)
    print(
        json.dumps(
            {
                "completed": result["completed"],
                "summary": {ds: groups[ds]["full"]["summary"] for ds in groups},
                "cost": cost,
            }
        ),
        flush=True,
    )
