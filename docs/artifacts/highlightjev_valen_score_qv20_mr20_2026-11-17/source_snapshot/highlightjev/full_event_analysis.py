"""CPU-only evaluation of full-coverage event construction and first local scoring."""

import json
import math
import os
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from .campaign import atomic, read
from .contracts import DIMENSIONS, digest, file_digest, probabilities, windows
from .event_context_analysis import ledger_rows
from .full_eval import paired_cluster_interval
from .process_guard import worker_is_alive
from .query_transfer_analysis import checked_runtime, official_case_metrics
from .tg_full import verify_prior

ARM = "FIRST_EVENT_SCORE"
PHASES = ("partition", "ranking", "first_score")
OLD_ARMS = (
    "QA5_context_weighted",
    "QA_event_relative",
    "A_event_only",
    "B_event_preferences",
    "TG_single",
    "QA5_max",
    "QA5_mean",
)


def _verify_files(folder, files, required):
    if not isinstance(files, dict) or not required <= set(files):
        raise ValueError("Completed scoring receipt is missing required artifacts")
    for name, sha in files.items():
        if Path(name).name != name or not (folder / name).is_file():
            raise ValueError("Invalid completed scoring artifact path")
        if file_digest(folder / name) != sha:
            raise ValueError("Completed scoring artifact changed: " + name)


def completed_score(folder, expected, key=None):
    """Accept an independently durable score even if the final case write was interrupted."""
    folder = Path(folder)
    path = folder / "score_complete.json"
    if not path.exists():
        return None
    receipt = read(path)
    if receipt.get("status") != "complete" or receipt.get("attempts") != expected:
        raise ValueError("Invalid first-score completion")
    if key is not None and receipt.get("key") != key:
        raise ValueError("Scoring completion case identity changed")
    required = {
        "score_plan.json",
        "responses.json",
        "prediction.json",
        "cache_receipt.json",
        "runtime_contracts.jsonl",
    }
    _verify_files(folder, receipt.get("files"), required)
    if set(receipt["files"]) != required:
        raise ValueError("Unexpected first-score completion artifact set")
    cache = read(folder / "cache_receipt.json")
    stats = cache["stages"]["first_score"]
    stats = stats.get("cache", stats)
    if any(stats.get(k) != v for k, v in {"queries": expected, "misses": 1, "hits": expected - 1}.items()):
        raise ValueError("Completed first-score Cached contract differs")
    if (folder / "complete.json").exists():
        full = read(folder / "complete.json")
        if full.get("status") != "complete" or (key is not None and full.get("key") != key):
            raise ValueError("Invalid case completion")
        _verify_files(
            folder,
            full.get("files"),
            required | {"partition.json", "ranking.json", "score_complete.json"},
        )
    return receipt


def _interval(value):
    if isinstance(value, list) and len(value) == 3:
        return {"id": value[0], "start": value[1], "end": value[2]}
    return value.get("interval", value)


def coverage(plan, prediction, duration):
    """Independently require every original 3s window, dimension and event membership."""
    expected = [(w.id, w.start, w.end) for w in windows(duration, 3)]
    actual = [(w["id"], w["start"], w["end"]) for w in map(_interval, plan["windows"])]
    if actual != expected:
        raise ValueError("First-score plan does not cover the full original 3s grid")
    for name in ("fresh_windows", "local"):
        values = [(w["id"], w["start"], w["end"]) for w in map(_interval, prediction[name])]
        if values != expected:
            raise ValueError("First-score prediction omitted or repeated an original window")
    pairs = [(e["window"], e["dimension"]) for e in plan["entries"]]
    wanted = {(wid, d) for wid, _, _ in expected for d in DIMENSIONS}
    qids = [e["question"]["id"] for e in plan["entries"]]
    if len(pairs) != len(wanted) or set(pairs) != wanted or len(set(qids)) != len(qids):
        raise ValueError("Exactly five unique first-score questions per original window required")
    cursor, events = 0.0, {}
    for event in plan["events"]:
        event = _interval(event)
        if (
            event["id"] in events
            or not math.isclose(event["start"], cursor, abs_tol=1e-8)
            or not 0 < event["end"] - event["start"] <= 12 + 1e-8
        ):
            raise ValueError("Events must partition the full timeline without gaps and stay within 12s")
        cursor = event["end"]
        events[event["id"]] = event
    if not math.isclose(cursor, duration, abs_tol=1e-8):
        raise ValueError("Events do not cover the full video")
    by_window = {wid: (start, end) for wid, start, end in expected}
    memberships = {}
    for entry in plan["entries"]:
        start, end = by_window[entry["window"]]
        event = events.get(entry["event"])
        if event is None or not event["start"] <= start < end <= event["end"]:
            raise ValueError("Scored window escapes its declared event")
        memberships.setdefault(entry["window"], set()).add(entry["event"])
    if any(len(v) != 1 for v in memberships.values()):
        raise ValueError("A window changed event membership between dimensions")
    return {
        "expected_windows": len(expected),
        "scored_windows": len(prediction["fresh_windows"]),
        "scored_dimensions": len(pairs),
        "covered_seconds": float(duration),
        "coverage_fraction": 1.0,
        "full_coverage": True,
    }


def behavior(plan, prediction, partition, ranking, duration):
    cover = coverage(plan, prediction, duration)
    dims = {}
    for dimension in DIMENSIONS:
        values = [w["dimensions"][dimension] for w in prediction["fresh_windows"]]
        known = [x["score"] for x in values if not x["unknown"]]
        dims[dimension] = {
            "windows": len(values),
            "unknown": sum(bool(x["unknown"]) for x in values),
            "known": len(known),
            "unknown_rate": sum(bool(x["unknown"]) for x in values) / len(values),
            "known_score_sum": float(sum(known)),
            "known_score_mean": float(np.mean(known)) if known else None,
            "known_score_range": [float(min(known)), float(max(known))] if known else None,
        }
    decisions = partition.get("decisions", partition.get("merge_decisions", []))
    successful_merges = cover["expected_windows"] - len(plan["events"])
    boundary_count = max(0, cover["expected_windows"] - 1)
    states = Counter(d["state"] for d in ranking["decisions"])
    graph = ranking["graph"]
    ignored = graph.get("ignored_cycle_edges", [])
    clear = states["consistent_preference"]
    unresolved = len(ranking["decisions"]) - clear
    return {
        "coverage": cover,
        "events": len(plan["events"]),
        "event_durations": [float(_interval(e)["end"] - _interval(e)["start"]) for e in plan["events"]],
        "partition": {
            "boundaries": boundary_count,
            "decisions": len(decisions),
            "merges": successful_merges,
            "merge_rate_all_boundaries": successful_merges / boundary_count if boundary_count else 0.0,
            "merge_rate_queried": successful_merges / len(decisions) if decisions else 0.0,
        },
        "ranking": {
            "pairs": len(ranking["decisions"]),
            "states": dict(states),
            "clear_preferences_before_cycle_filter": clear,
            "unresolved_pairs_before_cycle_filter": unresolved,
            "clear_preferences_after_cycle_filter": clear - len(ignored),
            "unresolved_pairs_after_cycle_filter": unresolved + len(ignored),
            "cycles": graph.get("cycles", []),
            "ignored_cycle_edges": ignored,
        },
        "dimensions": dims,
        "all_unknown_windows": sum(w["score"] is None for w in prediction["local"]),
        "weighted_score_mean_known": _mean([w["score"] for w in prediction["local"]]),
        "known_weight_mass_mean": _mean([w["known_weight_mass"] for w in prediction["local"]]),
        "old_local_scores_used": False,
    }


def _mean(values):
    known = [v for v in values if v is not None]
    return float(np.mean(known)) if known else None


def audit_calls(root, spec, exits, scored_responses, score_questions, replay_records=None):
    """Audit dynamic calls against their pre-forward contracts, without guessing pair IDs."""
    root = Path(root)
    cases = {row["key"]: row for row in spec["cases"]}
    contracts, contract_files, torn_contracts, contract_order = {}, {}, [], {}
    for key, case in cases.items():
        path = root / "cases" / key / "runtime_contracts.jsonl"
        if not path.exists():
            continue
        contract_files[str(path)] = file_digest(path)
        rows, torn = ledger_rows(path)
        contract_order[key] = []
        if torn:
            torn_contracts.append(torn)
        for contract in rows:
            qid = contract["qid"]
            if qid in contracts or contract["phase"] not in PHASES:
                raise ValueError("Repeated or invalid runtime question contract")
            if not isinstance(contract["input_tokens"], int) or contract["input_tokens"] <= 0:
                raise ValueError("Invalid runtime token contract")
            for field in ("question_sha256", "input_ids_sha256"):
                value = contract[field]
                if (
                    not isinstance(value, str)
                    or len(value) != 64
                    or any(c not in "0123456789abcdef" for c in value)
                ):
                    raise ValueError("Invalid runtime digest contract")
            contracts[qid] = contract | {"case_key": key, "shard": case["shard"]}
            contract_order[key].append(qid)

    counts, tokens = Counter(), 0
    by_phase = {phase: Counter() for phase in PHASES}
    by_shard, started, terminals, ledgers, torn_tails, started_order = {}, {}, {}, {}, [], {}
    for path in sorted(root.glob("shard_*/requests.jsonl")):
        shard = int(path.parent.name.removeprefix("shard_"))
        if not 0 <= shard < len(spec["max_attempts_per_shard"]):
            raise ValueError("Unexpected inference shard")
        ledgers[str(path)] = file_digest(path)
        rows, torn = ledger_rows(path)
        if torn:
            torn_tails.append(torn)
        shard_counts, shard_tokens = Counter(), 0
        active = None
        for event in rows:
            question, phase, status = event["question"], event["phase"], event["status"]
            qid, contract = question["id"], contracts.get(question["id"])
            if contract is None or status not in ("started", "complete", "failed"):
                raise ValueError("Uncontracted or invalid model ledger call")
            if (
                phase != contract["phase"]
                or shard != contract["shard"]
                or event["input_tokens"] != contract["input_tokens"]
                or digest(question) != contract["question_sha256"]
                or event.get("question_sha256") != contract["question_sha256"]
                or event.get("input_ids_sha256", contract["input_ids_sha256"]) != contract["input_ids_sha256"]
            ):
                raise ValueError("Model call differs from its runtime contract")
            if qid in score_questions and (phase != "first_score" or question != score_questions[qid]):
                raise ValueError("Model call differs from frozen first-score question")
            counts[status] += 1
            shard_counts[status] += 1
            by_phase[phase][status] += 1
            if status == "started":
                if qid in started or active is not None or event["attempt"] != shard_counts["started"]:
                    raise ValueError("Repeated question or invalid sequential attempt reservation")
                started[qid], active = event, qid
                started_order.setdefault(contract["case_key"], []).append(qid)
                tokens += event["input_tokens"]
                shard_tokens += event["input_tokens"]
            else:
                first = started.get(qid)
                if first is None or active != qid or qid in terminals or event["attempt"] != first["attempt"]:
                    raise ValueError("Invalid or duplicate model ledger terminal")
                for field in ("question", "phase", "input_tokens", "question_sha256"):
                    if event[field] != first[field]:
                        raise ValueError("Model terminal differs from its reservation")
                for field in ("input_ids_sha256", "prefix_sha256", "prefix_tokens", "suffix_tokens"):
                    if event.get(field) != first.get(field):
                        raise ValueError("Model terminal input audit differs from its reservation")
                terminals[qid], active = status, None
                if status == "complete":
                    probabilities(event["probabilities"], len(question["options"]))
                    if qid in scored_responses and event["probabilities"] != scored_responses[qid]:
                        raise ValueError("Saved responses do not match actual model ledger")
                    if replay_records is not None:
                        replay_records[qid] = event | {"case_key": contract["case_key"]}
        if shard_counts["started"] > spec["max_attempts_per_shard"][shard]:
            raise ValueError("Independent shard attempt cap exceeded")
        by_shard[str(shard)] = dict(shard_counts) | {"logical_input_tokens": shard_tokens}
    complete_ids = {qid for qid, status in terminals.items() if status == "complete"}
    if any(qids != contract_order[key][: len(qids)] for key, qids in started_order.items()):
        raise ValueError("Runtime contracts are not in actual forward-call order")
    if not set(scored_responses) <= complete_ids:
        raise ValueError("Scored response has no unique successful model ledger terminal")
    if set(scored_responses) - set(score_questions):
        raise ValueError("Saved response has no frozen scoring question")
    if (
        counts["started"] > spec["max_attempts"]
        or tokens > spec["max_logical_input_tokens"]
        or exits["worker_starts"] > spec["max_worker_starts"]
        or exits["gpu_seconds"] > spec["max_gpu_seconds"]
    ):
        raise ValueError("Independent resource cap exceeded")
    return {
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
        "counts_per_phase": {phase: dict(value) for phase, value in by_phase.items()},
        "counts_per_shard": by_shard,
        "ledger_sha256": ledgers,
        "runtime_contract_sha256": contract_files,
        "runtime_contracts": len(contracts),
        "contracts_without_started_call": sorted(set(contracts) - set(started)),
        "torn_ledger_tails": torn_tails,
        "torn_contract_tails": torn_contracts,
    }


def summarize_mechanisms(rows, mechanisms):
    valid = [mechanisms[r["key"]] for r in rows if r["key"] in mechanisms]
    counts = [v["events"] for v in valid]
    boundaries = sum(v["partition"]["boundaries"] for v in valid)
    merges = sum(v["partition"]["merges"] for v in valid)
    queried = sum(v["partition"]["decisions"] for v in valid)
    dims = {}
    for dimension in DIMENSIONS:
        values = [v["dimensions"][dimension] for v in valid]
        known, unknown = (sum(v[k] for v in values) for k in ("known", "unknown"))
        dims[dimension] = {
            "known": known,
            "unknown": unknown,
            "unknown_rate": unknown / (known + unknown) if known + unknown else None,
            "known_score_mean": sum(v["known_score_sum"] for v in values) / known if known else None,
        }
    return {
        "complete_cases": len(valid),
        "full_cases": len(rows),
        "source_videos": len({r["source_video"] for r in rows}),
        "events": sum(counts),
        "event_count_distribution": dict(sorted(Counter(counts).items())),
        "event_count_min_median_max": [min(counts), float(np.median(counts)), max(counts)]
        if counts
        else None,
        "event_durations": [d for v in valid for d in v["event_durations"]],
        "merges": merges,
        "boundary_decisions": queried,
        "merge_rate_all_boundaries": merges / boundaries if boundaries else None,
        "merge_rate_queried": merges / queried if queried else None,
        "ranking_pair_states": dict(sum((Counter(v["ranking"]["states"]) for v in valid), Counter())),
        "clear_preferences_after_cycle_filter": sum(
            v["ranking"]["clear_preferences_after_cycle_filter"] for v in valid
        ),
        "unresolved_pairs_after_cycle_filter": sum(
            v["ranking"]["unresolved_pairs_after_cycle_filter"] for v in valid
        ),
        "cases_with_cycles": sum(bool(v["ranking"]["cycles"]) for v in valid),
        "ignored_cycle_edges": sum(len(v["ranking"]["ignored_cycle_edges"]) for v in valid),
        "full_coverage_cases": sum(v["coverage"]["full_coverage"] for v in valid),
        "scored_windows": sum(v["coverage"]["scored_windows"] for v in valid),
        "all_unknown_windows": sum(v["all_unknown_windows"] for v in valid),
        "dimensions": dims,
    }


def evaluate(root):
    # Deferred imports keep the audit helpers CPU-only and independently testable.
    from .full_event_core import (
        assemble_partition,
        build_score_plan,
        export_scores,
        initial_plan,
        rank_events,
    )
    from .full_event_experiment import ARCHIVE, PROJECT, REFERENCE, verify

    root = Path(root)
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or (root / "results.json").exists():
        raise RuntimeError("One-time CPU evaluation required after worker exits")
    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if any(worker_is_alive(root, entry) for entry in exits["exits"].values()):
        raise RuntimeError("Owned model workers are still running")
    if Counter(r["dataset"] for r in spec["cases"]) != {"qv": 20, "mrhisum": 20}:
        raise ValueError("Evaluation must retain the original complete forty-case denominator")
    verify_prior(root)
    original_curves = read(REFERENCE / "frozen_curves.json")
    frozen, mechanisms, missing, used, answers, questions = {}, {}, [], {}, {}, {}
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        inputs = root / "inputs" / key
        curves = read(inputs / "reference_curves.json")
        if curves != original_curves[key] or set(curves) != set(OLD_ARMS):
            raise ValueError("Old curves changed or an old comparison condition is absent")
        curves[ARM] = None
        expected = len(windows(row["duration"], 3)) * len(DIMENSIONS)
        receipt = completed_score(folder, expected, key)
        if receipt is None:
            missing.append(key)
            frozen[key] = curves
            continue
        plan, responses = read(folder / "score_plan.json"), read(folder / "responses.json")
        weights = read(inputs / "weights.json")
        prediction = export_scores(plan, responses, weights, row["duration"], row["grid_seconds"])
        if prediction != read(folder / "prediction.json"):
            raise ValueError("First-score output does not reproduce from frozen raw responses")
        mechanisms[key] = behavior(
            plan, prediction, read(folder / "partition.json"), read(folder / "ranking.json"), row["duration"]
        )
        for entry in plan["entries"]:
            q = entry["question"]
            if q["id"] in questions:
                raise ValueError("First-score question identifier reused across cases")
            questions[q["id"]] = q
        if set(responses) & set(answers):
            raise ValueError("First-score response identifier reused across cases")
        answers.update(responses)
        curves[ARM] = [cell["score"] for cell in prediction["dense"]]
        for name in (
            "score_complete.json",
            "score_plan.json",
            "partition.json",
            "ranking.json",
            "responses.json",
            "prediction.json",
            "runtime_contracts.jsonl",
        ):
            used[str(folder / name)] = file_digest(folder / name)
        frozen[key] = curves
    records = {}
    cost = audit_calls(root, spec, exits, answers, questions, records)
    replayed_ids = set()
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        if key in missing:
            continue

        def replay(question, phase, case_key=key):
            qid = question["id"]
            actual = records.get(qid)
            if (
                actual is None
                or actual["question"] != question
                or actual["phase"] != phase
                or actual["case_key"] != case_key
                or qid in replayed_ids
            ):
                raise ValueError("Dynamic stage cannot reproduce its unique successful model calls")
            replayed_ids.add(qid)
            return actual["probabilities"]

        partition_plan = initial_plan(row)
        partition_answers = {
            entry["question"]["id"]: replay(entry["question"], "partition")
            for entry in partition_plan["questions"]
        }
        partition = assemble_partition(partition_plan, partition_answers)
        ranking = rank_events(row, partition["events"], lambda q: replay(q, "ranking"))
        plan = build_score_plan(row, partition, ranking)
        for name, value in (
            ("partition.json", partition),
            ("ranking.json", ranking),
            ("score_plan.json", plan),
        ):
            if value != read(folder / name):
                raise ValueError("Frozen dynamic stage does not reproduce from model ledger: " + name)
        for entry in plan["entries"]:
            replay(entry["question"], "first_score")
        expected_ids = {qid for qid, value in records.items() if value["case_key"] == key}
        if expected_ids - replayed_ids:
            raise ValueError("Completed case contains additional unplanned model calls")
        caches = read(folder / "cache_receipt.json")
        phase_counts = Counter(records[qid]["phase"] for qid in expected_ids)
        for phase in PHASES:
            stats = caches["stages"][phase]
            stats = stats.get("cache", stats)
            count = phase_counts[phase]
            expected_cache = {"queries": count, "misses": int(count > 0), "hits": max(0, count - 1)}
            if any(stats.get(k) != value for k, value in expected_cache.items()):
                raise ValueError("Stage cache receipt differs from actual model calls")
        if any(records[qid]["prefix_sha256"] != caches["prefix_sha256"] for qid in expected_ids):
            raise ValueError("A stage changed the frozen visual prefix")
        complete_path = folder / "complete.json"
        if complete_path.exists() and read(complete_path)["attempts"] != len(expected_ids):
            raise ValueError("Case completion attempt count differs from actual calls")
    if not missing and (
        cost["failed"]
        or cost["unresolved"]
        or cost["torn_ledger_tails"]
        or cost["torn_contract_tails"]
        or cost["contracts_without_started_call"]
        or cost["attempts"] != cost["successes"]
        or cost["counts_per_phase"]["first_score"].get("complete", 0) != len(answers)
        or set(records) != replayed_ids
    ):
        raise ValueError("Completed experiment accounting differs from dynamic frozen contracts")
    atomic(root / "frozen_curves.json", frozen)
    atomic(
        root / "prediction_freeze.json",
        {
            "files": used,
            "curves_sha256": file_digest(root / "frozen_curves.json"),
            "missing": missing,
            "labels_accessed": False,
            "full_denominator": {"qv": 20, "mrhisum": 20},
            "old_curves_reused_exactly": True,
            "new_arm": ARM,
            "logical_attempts": cost["attempts"],
        },
    )

    binding, qv, helpers, h5py, _ = checked_runtime(root)
    qv_labels = {
        str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())
    }
    old_metrics = read(REFERENCE / "results.json")["per_case"]
    per_case, summary_masks = {}, {}
    with h5py.File(binding["mr_labels"], "r") as mr_labels:
        for row in spec["cases"]:
            key, curves = row["key"], frozen[row["key"]]
            scores = official_case_metrics(row, curves, qv_labels, mr_labels, qv, helpers)
            for arm in OLD_ARMS:
                if scores[arm].keys() != old_metrics[key][arm].keys() or any(
                    abs(v - old_metrics[key][arm][metric]) > 1e-8 for metric, v in scores[arm].items()
                ):
                    raise ValueError("Old metric does not reproduce: " + key + ":" + arm)
            per_case[key] = scores
            if row["dataset"] == "mrhisum" and curves[ARM] is not None:
                group = mr_labels[row["vid"]]
                cps, gt = np.asarray(group["change_points"][:]), np.asarray(group["gt_summary"][:])
                arms = (ARM, "QA5_context_weighted", "B_event_preferences")
                masks = {a: helpers["summary_metric"](curves[a], cps, gt) for a in arms}
                padded = {
                    a: np.pad(masks[a]["summary"], (0, row["duration"] - masks[a]["prediction_length"]))
                    for a in arms
                }
                summary_masks[key] = {
                    "new_minus": {
                        a: {
                            "changed_seconds": int(np.sum(padded[ARM] != padded[a])),
                            "summary_changed": bool(np.any(padded[ARM] != padded[a])),
                        }
                        for a in arms
                        if a != ARM
                    },
                    "arms": masks,
                }
    summary, paired, diagnostics, examples = {}, {}, {}, {}
    for dataset in ("qv", "mrhisum"):
        rows = [r for r in spec["cases"] if r["dataset"] == dataset]
        keys = [r["key"] for r in rows]
        metrics = list(per_case[keys[0]][ARM])
        summary[dataset] = {
            arm: {metric: float(np.mean([per_case[k][arm][metric] for k in keys])) for metric in metrics}
            for arm in (*OLD_ARMS, ARM)
        }
        paired[dataset] = {
            arm: {
                metric: paired_cluster_interval(
                    [per_case[k][ARM][metric] - per_case[k][arm][metric] for k in keys],
                    [r["source_video"] for r in rows],
                )
                for metric in metrics
            }
            for arm in OLD_ARMS
        }
        diagnostics[dataset] = summarize_mechanisms(rows, mechanisms)
        primary = "VeryGood_mAP" if dataset == "qv" else "mAP50"
        ordered = sorted(
            (r for r in rows if r["key"] in mechanisms),
            key=lambda r: (
                per_case[r["key"]][ARM][primary] - per_case[r["key"]]["B_event_preferences"][primary],
                r["key"],
            ),
        )
        selected = list(dict.fromkeys(r["key"] for r in ordered[:2] + ordered[-2:]))
        examples[dataset] = [
            {"key": k, "metrics": per_case[k], "selection": "posthoc descriptive extremes"} for k in selected
        ]
    completed = len(spec["cases"]) - len(missing)
    result = {
        "status": "complete" if completed == 40 else "partial",
        "completed": completed,
        "total": 40,
        "new_arm": ARM,
        "summary": summary,
        "paired_first_event_score_minus": paired,
        "diagnostics": diagnostics,
        "per_case": per_case,
        "mechanisms": mechanisms,
        "summary_masks": summary_masks,
        "posthoc_examples": examples,
        "missing": missing,
        "cost": cost,
        "quality_comparison_valid": not missing and not cost["failed"] and not cost["unresolved"],
        "limits": [
            "Composite pipeline comparison: removes L1 screening, reconstructs/ranks all events, then scores all windows.",
            "Previously viewed QV20 from six source videos and Mr20; not an independent full-scope evaluation.",
            "No newly run A/B scoring arms; all seven prior conditions are reused exactly.",
            "Only native HD metrics and unchanged summary selector; no new grounding boundary evaluation.",
            "Incomplete first-score case receives zero metric credit on the full twenty-case dataset denominator.",
        ],
    }
    atomic(root / "results.json", result)
    (root / "REPORT.md").write_text(report(root, result, ARCHIVE))
    verify_prior(root)
    if helpers["torch"].cuda.is_initialized():
        raise ValueError("CPU evaluation initialized CUDA")
    atomic(
        root / "verification_receipt.json",
        {
            "old_sources_unchanged": True,
            "old_curves_reused_exactly": True,
            "old_metrics_reproduced": True,
            "new_outputs_reproduced_from_raw_responses": True,
            "all_completed_cases_have_full_3s_coverage": True,
            "dynamic_runtime_contracts_and_ledger_verified": True,
            "prediction_curves_frozen_before_label_access": True,
            "cpu_evaluation_model_calls": 0,
            "cuda_initialized": False,
            "missing_cases_receive_zero_credit": missing,
        },
    )
    atomic(
        root / "complete.json",
        {
            "status": result["status"],
            "completed": completed,
            "results_sha256": file_digest(root / "results.json"),
            "report_sha256": file_digest(root / "REPORT.md"),
            "verification_sha256": file_digest(root / "verification_receipt.json"),
            "attempts": cost["attempts"],
            "gpu_seconds": cost["gpu_seconds"],
            "completed_predictions_rerun": 0,
        },
    )
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for path in root.rglob("*"):
        if path.is_file() and path.suffix in (".json", ".jsonl", ".md", ".py", ".log", ".yaml"):
            target = ARCHIVE / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    destination = PROJECT / "docs/highlightjev_full_event_first_qv20_mr20_results_2026-11-17.md"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(root / "REPORT.md", destination)
    print(json.dumps({"summary": summary, "paired": paired, "cost": cost}, ensure_ascii=False), flush=True)
    return result


def report(root, result, archive):
    summary, paired, cost = result["summary"], result["paired_first_event_score_minus"], result["cost"]
    lines = [
        "# 全片事件构建、排序与首次评分：QV20 / Mr.HiSum20 结果",
        "",
        "## Material Passport",
        "",
        "- Origin Skill: academic-research-suite / experiment-agent",
        "- Origin Mode: run",
        "- Origin Date: 2026-11-17",
        "- Verification Status: ANALYZED（冻结响应CPU复算及动态合同核验）",
        "",
        "## 执行与主要结果",
        "",
        f"首次评分完整完成 {result['completed']}/40。取消L1候选筛选，原全片3秒窗口按相邻语义合并为最长12秒事件；"
        "全部事件参与双向mergesort比较，再将目标事件的明确/未定关系显式传给全片每个窗口的五维首次评分。",
        "只有一个新增条件FIRST_EVENT_SCORE；旧加权QA、旧排序、旧A/B、TG及max/mean全部直接复用。"
        "视频像素/PTS、query、维度等级、视频级权重、投影、评价与摘要选片器沿用原协议。",
        "存在技术缺失：缺失条件按零分计入每数据集20例的完整分母，配对差混合了技术失败与模型差异。"
        if result["missing"]
        else "40例首次评分均完整，无技术失败记零项。",
        "",
        "| 方法 | QV mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for arm in (*OLD_ARMS, ARM):
        qv, mr = summary["qv"][arm], summary["mrhisum"][arm]
        lines.append(
            f"| {arm} | {qv['VeryGood_mAP']:.4f} | {qv['VeryGood_Hit1']:.2f} | "
            f"{mr['mAP50']:.4f} | {mr['mAP15']:.4f} | {mr['F1']:.4f} |"
        )
    lines += [
        "",
        "## FIRST_EVENT_SCORE 对各旧条件的配对差",
        "",
        "| 数据集/指标 | 旧条件 | 差值(pp) | 95%源视频配对区间 | 升/降/平 |",
        "|---|---|---:|---|---|",
    ]
    for dataset, comparisons in paired.items():
        for arm, metrics in comparisons.items():
            for metric, value in metrics.items():
                lo, hi = value["bootstrap_95ci_pp"]
                lines.append(
                    f"| {dataset}/{metric} | {arm} | {value['mean_pp']:+.4f} | "
                    f"[{lo:+.4f}, {hi:+.4f}] | "
                    f"{value['improved']}/{value['worse']}/{value['unchanged']} |"
                )
    lines += ["", "## 机制检查", ""]
    for dataset, diag in result["diagnostics"].items():
        rate = diag["merge_rate_all_boundaries"]
        lines.append(
            f"- {dataset}：完成{diag['complete_cases']}/20，"
            f"事件数分布{diag['event_count_distribution']}；合并{diag['merges']}次，"
            f"全边界合并率{rate if rate is not None else 'NA'}；"
            f"全窗覆盖{diag['full_coverage_cases']}例、评分{diag['scored_windows']}个窗口。"
        )
        lines.append(
            f"  过滤环后明确偏好{diag['clear_preferences_after_cycle_filter']}对、"
            f"未定{diag['unresolved_pairs_after_cycle_filter']}对；"
            f"{diag['cases_with_cycles']}例有环，剔除{diag['ignored_cycle_edges']}条环内边。"
        )
        for dimension, values in diag["dimensions"].items():
            lines.append(
                f"  {dimension}：U={values['unknown']}，known={values['known']}，"
                f"已知等级均值={values['known_score_mean']}。"
            )
    lines += [
        "",
        "## 成本与核验",
        "",
        f"独立新增{cost['attempts']}次尝试：成功{cost['successes']}、失败{cost['failed']}、"
        f"未完成{cost['unresolved']}。三阶段分别计费：{cost['counts_per_phase']}。",
        f"逻辑输入{cost['logical_input_tokens']:,} token，生成0 token，零重试；"
        f"{cost['worker_starts']}个worker累计{cost['gpu_seconds']:.3f}秒"
        f"（{cost['gpu_seconds'] / 3600:.4f} GPUh）。共享视觉prefix每题计入逻辑token。",
        "每个实际调用与预先fsync的精确合同、唯一开始/完成账本对应；所有首次评分从原始概率复算。"
        "预测曲线在打开标注前冻结，旧曲线逐值复用、旧逐例指标复现，旧源哈希保全。",
        "",
        "## 可以与不能得出的结论",
        "",
        "这是复合流程对照，同时改变候选覆盖、事件划分、比较集合和首次评分上下文，不能把结果归因于单个因素。"
        "本轮没有新A/B，也不能用它单独估计显式事件偏好文本的因果效果。",
        "全窗覆盖是执行覆盖，不能证明语义事件边界准确或grounding定位提高。只评价HD和原摘要选片器，"
        "没有新增grounding边界评价。事件关系是显式文本上下文，没有继承旧语言模型隐状态。",
        "QV20仅6个源视频，Mr20为20个视频；样本此前已查看。源视频配对区间不能替代独立全量测试。"
        "U会改变有效权重归一化；逐维U率与已知分值单独报告。未定比较和环不强行转成偏好。",
        "没有新增权重学习、TG推理、音频、边界修正或自动扩到全量。",
        "",
        f"运行目录：`{root}`。源码、动态提示、原始概率、账本及合同归档于 `{archive}`。",
    ]
    return "\n".join(lines) + "\n"
