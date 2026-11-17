"""Seven fixed SVHighlights videos, four new Cached TG queries each; zero retries."""

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import multiprocessing
import os
import shutil
import time
import traceback
from pathlib import Path

from .campaign import atomic, read
from .contracts import file_digest, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive
from .svh_complementarity import budget_allocation, overlap_stats
from .tg_full import verify_prior
from .tg_m2m4_pilot import visual_prefix
from .tg_pilot import TGBackend, independent_probabilities
from .tg_svh_sport import restore_pixels
from .tg_svhighlights import official_metrics, project_svh

VERSION = "SVH_QUERY28_20261115_V1"
PROJECT = Path("/home/linyifei/MERIT")
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_svh_query28_2026-11-15"
REPORT = PROJECT / "docs/highlightjev_svh_query28_results_2026-11-15.md"
NEW_ARMS = ("short_kinetic", "short_affect", "event_kinetic", "event_affect")
OLD_ARMS = ("TG_single", "old_kinetic", "old_affect", "TG5_sport_mean", "TG5_context_weighted")
FIELDS = (
    "model",
    "model_revision",
    "model_manifest_sha256",
    "vendor",
    "upstream_commit",
    "fps",
    "max_frames",
    "visual_tokens",
    "context",
    "max_pts_drift_seconds",
)
SHORT = {
    "kinetic": "locate skilled, difficult, risky, fast, impactful or meaningfully completed sports actions worth watching on their own; motion, routine preparation and transitions alone are insufficient.",
    "affect": "locate clearly triggered, visible emotional reactions worth watching on their own, with a visible connection to the triggering match event; an isolated reacting person or routine social expression is insufficient.",
}
EVENTS = {
    "american_football": {
        "kinetic": "a receiver catches a pass under defensive pressure, or a ball carrier breaks through a tackle.",
        "affect": "players visibly celebrate immediately after a touchdown or a defensive stop shown in the match.",
    },
    "baseball": {
        "kinetic": "a batter hits a pitch and starts running to a base, or a fielder completes a catch or throw to make an out.",
        "affect": "players visibly celebrate a home run or an out immediately after that play.",
    },
    "ice_hockey": {
        "kinetic": "a player shoots toward the goal, a goalkeeper makes a save, or players contest the puck through a body check.",
        "affect": "players visibly celebrate immediately after a goal shown in the match.",
    },
    "race": {
        "kinetic": "a racing vehicle overtakes another in a close contest or visibly recovers from a loss of control.",
        "affect": "a driver or team visibly celebrates a race finish, or reacts strongly to a crash shown in the race.",
    },
    "rugby": {
        "kinetic": "a ball carrier breaks through a defensive line or is brought down in a contested tackle.",
        "affect": "players visibly celebrate immediately after a try shown in the match.",
    },
    "soccer": {
        "kinetic": "a player shoots toward the goal or a goalkeeper makes a save.",
        "affect": "players visibly celebrate immediately after a goal shown in the match.",
    },
    "volleyball": {
        "kinetic": "a player spikes, blocks an attack or makes a diving save during a rally.",
        "affect": "players visibly celebrate immediately after winning a rally shown in the match.",
    },
}
SAFE = " Use only visible sampled evidence; do not infer unheard audio or unobserved actions."


def select_rows(rows):
    if len(rows) != 35 or len({r["key"] for r in rows}) != 35:
        raise ValueError("Require all original35 identities")
    if set(r["sport"] for r in rows) != set(EVENTS):
        raise ValueError("Require seven original sports")
    chosen = []
    for sport in sorted(EVENTS):
        row = min(
            (r for r in rows if r["sport"] == sport),
            key=lambda r: hashlib.sha256((VERSION + ":" + r["key"]).encode()).hexdigest(),
        )
        chosen.append(
            row
            | {
                "original_shard": row["shard"],
                "shard": len(chosen) % 2,
                "formal_questions": 4,
                "new_attempts": 4,
            }
        )
    return chosen


def questions(row):
    if (
        row["dataset"] != "svhighlights"
        or row["query_condition"] != f"Highlight of this {row['sport']} video."
    ):
        raise ValueError("Unexpected task or sport")
    prefix = f"Within moments satisfying the user request {json.dumps(row['query_condition'])}, "
    result = []
    for arm in NEW_ARMS:
        form, dimension = arm.split("_", 1)
        body = (
            SHORT[dimension] if form == "short" else "locate moments where " + EVENTS[row["sport"]][dimension]
        )
        result.append(
            {"id": f"{VERSION}:{row['key']}:{arm}", "task": "grounding", "query": prefix + body + SAFE}
        )
    return result


def check_plan(spec):
    old = read(Path(spec["reference_root"]) / "scope.json")
    if spec["version"] != VERSION or spec["cases"] != select_rows(old["cases"]):
        raise ValueError("Frozen query28 selection changed")
    if any(spec[f] != old[f] for f in FIELDS):
        raise ValueError("Model or input condition changed")
    limits = {
        "execution_authorized": True,
        "formal_new_questions": 28,
        "max_attempts": 28,
        "diagnostic_new_questions": 0,
        "retries": 0,
        "control_model_calls": 0,
        "max_logical_input_tokens": 28 * 24576,
        "max_worker_starts": 2,
        "max_concurrent_gpus": 2,
        "max_worker_seconds": 600,
        "max_gpu_seconds": 1200,
        "max_attempts_per_shard": [16, 12],
        "max_cpu_workers": 4,
    }
    if any(spec[k] != v for k, v in limits.items()):
        raise ValueError("Independent budget changed")
    if spec["prompt_spec"] != {"short": SHORT, "events": EVENTS, "safety": SAFE}:
        raise ValueError("New prompt definitions changed")


def prepare(root, reference):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU preparation required")
    old, done = read(reference / "scope.json"), read(reference / "complete.json")
    if (
        done["status"] != "complete"
        or done["completed"] != 35
        or file_digest(reference / "results.json") != done["results_sha256"]
    ):
        raise ValueError("Complete immutable context35 reference required")
    root.mkdir(parents=True, exist_ok=False)
    rows = select_rows(old["cases"])
    spec = {f: old[f] for f in FIELDS}
    spec.update(
        version=VERSION,
        reference_root=str(reference),
        sport_root=old["reference_root"],
        original_root=old["original_root"],
        run_root=str(root),
        cases=rows,
        total_cases=7,
        reused_cases=0,
        execution_authorized=True,
        authorization="User: 先用已有35场做互补性诊断，再按七种运动各一场做28次TG查询对照；原帧和其他设置不变，旧结果不重跑",
        budget_owner="Independent 28-query user-authorized diagnostic; no old quota transfer",
        formal_new_questions=28,
        max_attempts=28,
        diagnostic_new_questions=0,
        max_attempts_per_shard=[16, 12],
        max_logical_input_tokens=28 * 24576,
        generated_tokens=0,
        retries=0,
        control_model_calls=0,
        max_worker_starts=2,
        max_concurrent_gpus=2,
        max_worker_seconds=600,
        max_gpu_seconds=1200,
        max_queue_seconds=3600,
        max_stall_seconds=300,
        max_cpu_workers=4,
        max_cpu_prepare_seconds=3600,
        min_free_disk_bytes=30 * 1024**3,
        prompt_spec={"short": SHORT, "events": EVENTS, "safety": SAFE},
        selection_rule="Minimum SHA256(VERSION:key) within each sport; no metric/GT selection",
        labels_previously_viewed=True,
        complementarity_changes_prompts=False,
        evaluation_new_predictions_after_all_workers_exit=True,
        intervention="Query wording only; short compresses rules, event narrows event coverage",
        cache_policy="Official video_cache: first formal query builds prefix and uses cached suffix path; next three hit; no fresh/warmup/repeat query",
        failure_policy="Zero retries; full7 denominator; incomplete case zero new metric contribution; retain raw partial results",
        new_sampling_audio_QA_weight_L2_L3_calls=0,
    )
    check_plan(spec)
    write_json(root / "scope.json", spec)
    write_json(
        root / "selection.json",
        {"rule": spec["selection_rule"], "cases": rows, "selected_before_new_analysis": True},
    )
    write_json(
        root / "prompt_manifest.json",
        {"version": VERSION, "cases": [{"key": r["key"], "questions": questions(r)} for r in rows]},
    )
    protected = dict(read(reference / "prior_predictions.json")["files"])
    protected.update(read(reference / "prediction_freeze.json")["files"])
    protected.update(read(reference / "results.json")["cost"]["ledger_sha256"])
    for name in ("model_manifest.json", "evaluation_binding.json", "svhighlights_eval.py"):
        shutil.copy2(reference / name, root / name)
        protected[str(reference / name)] = file_digest(reference / name)
    for name in ("scope.json", "complete.json", "results.json", "preparation.json"):
        protected[str(reference / name)] = file_digest(reference / name)
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ("<|vision_end|>", "<|video_pad|>")]
    receipts = []
    for row in rows:
        src, dst = reference / "inputs" / row["key"], root / "inputs" / row["key"]
        dst.mkdir(parents=True)
        for name, dest in (
            ("input.json", "input.json"),
            ("coverage.json", "coverage.json"),
            ("cpu_complete.json", "reference_cpu_complete.json"),
        ):
            shutil.copy2(src / name, dst / dest)
            protected[str(src / name)] = file_digest(src / name)
        record = read(dst / "input.json")
        before = read(Path(old["reference_root"]) / "inputs" / row["key"] / "tg_contracts.json")[0]
        contracts = []
        for arm, q in zip(NEW_ARMS, questions(row), strict=True):
            batch = make_batch(processor, record, q, spec["context"])
            prefix = visual_prefix(batch["input_ids"][0].tolist(), *markers)
            psha = tensor_digest(batch["input_ids"][0, : len(prefix)])
            msha = tensor_digest(batch["score_mask"])
            if (
                psha != before["visual_prefix_sha256"]
                or msha != before["score_mask_sha256"]
                or batch["decision_tasks"].tolist() != [0]
            ):
                raise ValueError("TG visual prefix, mask or task changed")
            contracts.append(
                {
                    "arm": arm,
                    "question": q,
                    "input_tokens": batch["input_ids"].numel(),
                    "input_ids_sha256": tensor_digest(batch["input_ids"]),
                    "score_mask_sha256": msha,
                    "visual_prefix_sha256": psha,
                }
            )
        write_json(dst / "tg_contracts.json", contracts)
        receipts.append(
            {
                "key": row["key"],
                "shard": row["shard"],
                "logical_tokens": sum(c["input_tokens"] for c in contracts),
                "max_input_tokens": max(c["input_tokens"] for c in contracts),
            }
        )
    write_json(root / "prior_predictions.json", {"files": protected, "control_model_calls": 0})
    verify_prior(root)
    totals = [sum(r["logical_tokens"] for r in receipts if r["shard"] == i) for i in range(2)]
    if sum(totals) > spec["max_logical_input_tokens"]:
        raise ValueError("Token cap exceeded")
    write_json(
        root / "cpu_contracts.json",
        {
            "cases": receipts,
            "prepared": 7,
            "exact_logical_tokens_per_shard": totals,
            "exact_total_logical_tokens": sum(totals),
            "same_visual_prefix_and_score_mask": True,
            "new_model_calls": 0,
            "gpu_allocations": 0,
        },
    )
    print(
        {"prepared": 7, "new_queries": 28, "tokens": sum(totals), "keys": [r["key"] for r in rows]},
        flush=True,
    )


def preprocess(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only original pixel restoration")
    spec = read(root / "scope.json")
    with (root / "preprocessing_started.json").open("x") as handle:
        json.dump({"pid": os.getpid(), "time": time.time()}, handle)
    receipts = []
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=4, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        jobs = {pool.submit(restore_pixels, str(root), r["key"]): r["key"] for r in spec["cases"]}
        for future in concurrent.futures.as_completed(jobs, timeout=spec["max_cpu_prepare_seconds"]):
            receipts.append(future.result())
            atomic(
                root / "preprocessing_status.json",
                {
                    "prepared": len(receipts),
                    "total": 7,
                    "latest": jobs[future],
                    "time": time.time(),
                    "new_model_calls": 0,
                },
            )
            print({"restored": len(receipts), "key": jobs[future]}, flush=True)
    write_json(root / "pixel_restoration.json", {"prepared": 7, "cases": receipts, "gpu_allocations": 0})


def freeze(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or read(root / "pixel_restoration.json")["prepared"] != 7:
        raise ValueError("CPU input restoration incomplete")
    check_plan(read(root / "scope.json"))
    verify_prior(root)
    if read(root / "complementarity35/complete.json")["completed"] != 35:
        raise ValueError("Finish offline complementarity before new inference")
    review = read(root / "cpu_review.json")
    if not review["passed"]:
        raise ValueError("CPU review failed")
    for name, sha in review["checked_sources"].items():
        if file_digest(name) != sha:
            raise ValueError("Reviewed source changed: " + name)
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, target / p.name)
    names = [
        "scope.json",
        "selection.json",
        "prompt_manifest.json",
        "evaluation_binding.json",
        "svhighlights_eval.py",
        "model_manifest.json",
        "prior_predictions.json",
        "cpu_contracts.json",
        "pixel_restoration.json",
        "cpu_review.json",
        "cpu_tests.log",
        "cpu_lint.log",
        "PROTOCOL.md",
        "run_pipeline.py",
        "complementarity35/complete.json",
        "complementarity35/analysis.json",
    ]
    files = {n: file_digest(root / n) for n in names}
    files.update({str(p.relative_to(root)): file_digest(p) for p in (root / "inputs").rglob("*.json")})
    write_json(
        root / "preparation.json",
        {
            "files": files,
            "sources": {str(p.relative_to(root)): file_digest(p) for p in target.glob("*.py")},
            "new_model_calls": 0,
            "gpu_allocations": 0,
        },
    )


def verify(root):
    for group in ("files", "sources"):
        for path, sha in read(root / "preparation.json")[group].items():
            if file_digest(root / path) != sha:
                raise ValueError("Frozen source/input changed: " + path)
    spec = read(root / "scope.json")
    check_plan(spec)
    add_vendor(spec["vendor"])
    return spec


def worker(root, index):
    import numpy as np
    import torch

    from .full_l1 import release_new_pixels
    from .run import Ledger

    spec = verify(root)
    if os.environ.get("CUDA_VISIBLE_DEVICES") != read(root / f"launch_{index}.json")["gpu_uuid"]:
        raise RuntimeError("Bounded queue required")
    folder = root / f"shard_{index}"
    folder.mkdir(exist_ok=False)
    write_json(folder / "started.json", {"pid": os.getpid(), "time": time.time()})
    count = spec["max_attempts_per_shard"][index]
    tokens = read(root / "cpu_contracts.json")["exact_logical_tokens_per_shard"][index]
    ledger = Ledger(
        folder / "requests.jsonl",
        None,
        {"max_attempts": count, "max_logical_input_tokens": tokens, "max_worker_seconds": 600},
    )
    completed, backend, current = [], None, None
    try:
        processor = load_processor(spec["model"])
        for row in (r for r in spec["cases"] if r["shard"] == index):
            current = row["key"]
            atomic(
                folder / "progress.json",
                {
                    "phase": "loading",
                    "case": current,
                    "completed": len(completed),
                    "attempts": ledger.attempts,
                    "time": time.time(),
                },
            )
            inp, out = root / "inputs" / current, root / "cases" / current
            out.mkdir(parents=True, exist_ok=False)
            record, contracts = read(inp / "input.json"), read(inp / "tg_contracts.json")
            if file_digest(inp / "pixels.npy") != read(inp / "cpu_complete.json")["files"]["pixels.npy"]:
                raise ValueError("Pixel file changed")
            pixels = torch.from_numpy(np.load(inp / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Original pixel tensor changed")
            if backend is None:
                backend = TGBackend(spec["model"], processor, record, pixels, spec["context"])
                write_json(folder / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            ledger.backend = backend
            for q, contract in zip(questions(row), contracts, strict=True):
                batch, info = backend.cpu_batch(q)
                if (
                    q != contract["question"]
                    or info["input_tokens"] != contract["input_tokens"]
                    or tensor_digest(batch["input_ids"]) != contract["input_ids_sha256"]
                    or tensor_digest(batch["score_mask"]) != contract["score_mask_sha256"]
                    or info["prefix_sha256"] != contract["visual_prefix_sha256"]
                ):
                    raise ValueError("Frozen query contract changed")
            curves = {}
            with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                for arm, q in zip(NEW_ARMS, questions(row), strict=True):
                    atomic(
                        folder / "progress.json",
                        {
                            "phase": "TG",
                            "case": current,
                            "arm": arm,
                            "completed": len(completed),
                            "attempts": ledger.attempts,
                            "time": time.time(),
                        },
                    )
                    curves[arm] = independent_probabilities(ledger(q, "pipeline"), record["grid_thw"][0])
                    write_json(
                        out / f"{arm}.json",
                        {
                            "question": q,
                            "probabilities": curves[arm],
                            "logits": backend.last_logits,
                            "cache": dict(stats),
                        },
                    )
                if stats["queries"] != 4 or stats["misses"] != 1 or stats["hits"] != 3 or stats["evictions"]:
                    raise ValueError("Official Cached lifecycle changed")
                cache = dict(stats)
            write_json(
                out / "prediction.json",
                {
                    "key": current,
                    "bounds": record["score_bounds"],
                    "curves": curves,
                    "questions": questions(row),
                },
            )
            write_json(
                out / "dense.json",
                {
                    a: project_svh(p, record["score_bounds"], row["duration"], row["n_clips"])
                    for a, p in curves.items()
                },
            )
            write_json(
                out / "cache_stats.json",
                {
                    "stats": cache,
                    "prefix_sha256": backend.prefix_sha256,
                    "feature_sha256": backend.feature_sha256,
                    "feature_id": backend.feature_id,
                },
            )
            write_json(
                out / "complete.json",
                {
                    "status": "complete",
                    "key": current,
                    "files": {p.name: file_digest(p) for p in out.glob("*.json")},
                },
            )
            release_new_pixels(root, current)
            completed.append(current)
            ledger.answers.clear()
            atomic(
                folder / "progress.json",
                {
                    "phase": "between_videos",
                    "completed": len(completed),
                    "attempts": ledger.attempts,
                    "time": time.time(),
                },
            )
        if ledger.attempts != count or ledger.successes != count or ledger.tokens != tokens:
            raise ValueError("Completed ledger differs from frozen plan")
        write_json(
            folder / "complete.json",
            {
                "completed": len(completed),
                "keys": completed,
                "attempts": ledger.attempts,
                "successes": ledger.successes,
                "logical_input_tokens": ledger.tokens,
                "ledger_sha256": file_digest(ledger.path),
            },
        )
    except BaseException as exc:
        write_json(
            folder / "failure.json",
            {
                "case": current,
                "error": repr(exc),
                "traceback": traceback.format_exc(),
                "completed": len(completed),
                "attempts": ledger.attempts,
                "logical_input_tokens": ledger.tokens,
                "retry": False,
            },
        )
        raise


def evaluate(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise ValueError("CPU-only evaluation")
    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if any(worker_is_alive(root, e) for e in exits["exits"].values()):
        raise ValueError("All workers must exit before new evaluation")
    verify_prior(root)
    reference, sport, original = (Path(spec[k]) for k in ("reference_root", "sport_root", "original_root"))
    predictions, frozen, missing = {}, {}, []
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        old = read(original / "cases" / key / "dense.json")
        old5 = read(sport / "cases" / key / "prediction.json")
        record = read(root / "inputs" / key / "input.json")
        pred = {
            "TG_single": [c["score"] for c in old["TG_single"]],
            "TG5_sport_mean": [
                c["score"] for c in read(sport / "cases" / key / "dense.json")["TG5_sport_mean"]
            ],
            "TG5_context_weighted": [
                c["score"] for c in read(reference / "cases" / key / "weighted_prediction.json")["dense"]
            ],
        }
        for d in ("kinetic", "affect"):
            pred["old_" + d] = [
                c["score"]
                for c in project_svh(
                    old5["dimension_probabilities"][d], old5["bounds"], row["duration"], row["n_clips"]
                )
            ]
        pred.update(dict.fromkeys(NEW_ARMS))
        if not (folder / "complete.json").exists():
            missing.append(key)
        else:
            for name, sha in read(folder / "complete.json")["files"].items():
                if file_digest(folder / name) != sha:
                    raise ValueError("Prediction changed before evaluation")
                frozen[str(folder / name)] = sha
            new = read(folder / "prediction.json")
            dense = read(folder / "dense.json")
            if new["questions"] != questions(row) or new["bounds"] != record["score_bounds"]:
                raise ValueError("New prediction contract changed")
            for arm in NEW_ARMS:
                rebuilt = project_svh(new["curves"][arm], new["bounds"], row["duration"], row["n_clips"])
                if rebuilt != dense[arm]:
                    raise ValueError("Temporal projection changed")
                pred[arm] = [c["score"] for c in dense[arm]]
        predictions[key] = pred
    write_json(
        root / "prediction_freeze.json",
        {
            "files": frozen,
            "missing": missing,
            "denominator": 7,
            "new_predictions_evaluated": False,
            "complementarity_previously_read_existing_GT": True,
        },
    )
    binding = read(root / "evaluation_binding.json")
    if file_digest(binding["labels_path_for_separate_evaluation"]) != binding["labels_sha256"]:
        raise ValueError("Label source changed")
    labels = {
        r["vid"]: r["saliency_scores"] for r in read(Path(binding["labels_path_for_separate_evaluation"]))
    }
    module = importlib.util.spec_from_file_location("frozen_svh_query28", root / "svhighlights_eval.py")
    official = importlib.util.module_from_spec(module)
    module.loader.exec_module(official)
    per_case, recalls = {}, {}
    for row in spec["cases"]:
        key = row["key"]
        per_case[key], recalls[key] = {}, {}
        dt = [min(2, int(row["duration"]) - i * 2) for i in range(row["n_clips"])]
        base_alloc = budget_allocation(predictions[key]["TG_single"], dt)
        for arm in OLD_ARMS + NEW_ARMS:
            values = predictions[key][arm]
            per_case[key][arm] = (
                official_metrics(official, {row["vid"]: values}, labels)
                if values is not None
                else dict.fromkeys(("HL-mAP", "HL-Hit1", "HL-Hitk", "HL-IoU"), 0.0)
            )
            recalls[key][arm] = (
                overlap_stats(base_alloc, budget_allocation(values, dt), labels[row["vid"]], dt)
                if values is not None
                else None
            )
        old_metrics = read(reference / "results.json")["per_case"][key]
        for arm in ("TG_single", "TG5_sport_mean", "TG5_context_weighted"):
            if per_case[key][arm] != old_metrics[arm]:
                raise ValueError("Old metrics did not reproduce exactly")
    # Match the existing evaluator's aggregate rounding, rather than averaging
    # already rounded per-video AP. Missing cases retain the seven-video denominator.
    metrics = {}
    for arm in OLD_ARMS + NEW_ARMS:
        valid = [r for r in spec["cases"] if predictions[r["key"]][arm] is not None]
        measured = (
            official_metrics(official, {r["vid"]: predictions[r["key"]][arm] for r in valid}, labels)
            if valid
            else dict.fromkeys(("HL-mAP", "HL-Hit1", "HL-Hitk", "HL-IoU"), 0.0)
        )
        metrics[arm] = {m: value * len(valid) / 7 for m, value in measured.items()}
    attempts = successes = tokens = 0
    hashes, ids = {}, set()
    for path in root.glob("shard_*/requests.jsonl"):
        hashes[str(path)] = file_digest(path)
        for e in (json.loads(line) for line in path.read_text().splitlines()):
            if e["question"]["task"] != "grounding" or not e["question"]["id"].startswith(VERSION + ":"):
                raise ValueError("Unexpected new query")
            if e["status"] == "started":
                if e["question"]["id"] in ids:
                    raise ValueError("Unexpected repeated query")
                ids.add(e["question"]["id"])
                attempts += 1
                tokens += e["input_tokens"]
            successes += e["status"] == "complete"
    if (
        attempts > 28
        or tokens > spec["max_logical_input_tokens"]
        or exits["gpu_seconds"] > spec["max_gpu_seconds"]
    ):
        raise ValueError("Independent budget exceeded")
    if not missing and (
        attempts != 28
        or successes != 28
        or tokens != read(root / "cpu_contracts.json")["exact_total_logical_tokens"]
    ):
        raise ValueError("Complete accounting mismatch")
    result = {
        "status": "complete" if not missing else "incomplete",
        "completed": 7 - len(missing),
        "fixed_denominator": 7,
        "missing": missing,
        "metrics": metrics,
        "per_case": per_case,
        "budget10_recall": recalls,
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
        "control_model_calls": 0,
        "event_query_AP_is_not_event_grounding_accuracy": True,
        "only_seven_diagnostic_videos_no_generalization_claim": True,
    }
    write_json(root / "results.json", result)
    lines = [
        "# SVHighlights七场：28次TG查询表达对照",
        "",
        f"完成{result['completed']}/7场；四种新查询各7条，旧对照直接复用。",
        "",
        "| 方法 | 七场mAP | Hit1 |",
        "|---|---:|---:|",
    ]
    for a, m in metrics.items():
        lines.append(f"| {a} | {m['HL-mAP']:.2f} | {m['HL-Hit1']:.2f} |")
    lines += [
        "",
        "## 逐场AP",
        "",
        "| 视频 | " + " | ".join(OLD_ARMS + NEW_ARMS) + " |",
        "|---|" + "---:|" * len(OLD_ARMS + NEW_ARMS),
    ]
    for row in spec["cases"]:
        lines.append(
            "| "
            + row["key"]
            + " | "
            + " | ".join(f"{per_case[row['key']][a]['HL-mAP']:.2f}" for a in OLD_ARMS + NEW_ARMS)
            + " |"
        )
    lines += [
        "",
        "## 解释边界",
        "",
        "短版压缩了规则并改变文字长度；不是严格只改长度的因果实验。事件版缩窄目标事件集合；对原高光标签的AP不是该具体事件的grounding准确率，低AP也不能证明未识别该事件。",
        "五维其余三维没有新推理；本轮不生成新五维融合算法、不修改权重。原512帧、真实PTS、像素、时间格、模型及官方Cached后缀路径相同。每场首题在Cached内部建前缀，其后三题命中；没有fresh、额外预热或重复调用。",
        "7场在读取本轮互补性统计前按固定ID哈希每运动选一场。这35场此前均已看过结果，不能作为独立未见验证。失败保留全7分母，零重试；完整原始概率、logit和输入契约留存。",
        f"新增{attempts}/28次，成功{successes}；逻辑输入token {tokens:,}；GPU生命周期{exits['gpu_seconds']:.3f}秒。旧结果未重跑。",
        "各方法10%预算下的召回、独有命中和额外未标注时长保存在results.json的budget10_recall。未加入新音频、采样、QA、权重或L2/L3。",
    ]
    text = "\n".join(lines) + "\n"
    (root / "REPORT.md").write_text(text)
    REPORT.write_text(text)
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
        if p.is_file() and p.suffix in (".json", ".jsonl", ".py", ".md", ".log", ".csv"):
            target = ARCHIVE / p.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
    print({"completed": result["completed"], "mAP": {a: m["HL-mAP"] for a, m in metrics.items()}}, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=("prepare", "complementarity", "preprocess", "freeze", "queue", "worker", "evaluate"),
    )
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--shard", type=int)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.root, args.reference)
    elif args.action == "complementarity":
        from .svh_complementarity import run

        run(args.root, Path(read(args.root / "scope.json")["reference_root"]))
    elif args.action == "queue":
        from .tg_full import queue

        queue(args.root, verify_fn=verify, module="highlightjev.tg_svh_query28")
    elif args.action == "worker":
        worker(args.root, args.shard)
    else:
        globals()[args.action](args.root)


if __name__ == "__main__":
    main()
