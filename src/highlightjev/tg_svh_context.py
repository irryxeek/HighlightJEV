"""Video-level Cached QA weights over immutable sport-conditioned SVH35 TG curves."""

import argparse
import concurrent.futures
import importlib.util
import json
import math
import multiprocessing
import os
import shutil
import time
import traceback
from collections import Counter
from pathlib import Path

from .campaign import atomic, read
from .contracts import DIMENSIONS, file_digest, grade, write_json
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive
from .tg_full import verify_prior
from .tg_fusion_analysis import mean_fusion
from .tg_m2m4_pilot import RULES, visual_prefix
from .tg_pilot import independent_probabilities
from .tg_svh_sport import restore_pixels
from .tg_svhighlights import official_metrics, project_svh

VERSION = "SVH35_context_weights_20261115_v1"
PROJECT = Path("/home/linyifei/MERIT")
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_svh_context35_2026-11-15"
REPORT = PROJECT / "docs/highlightjev_svh_context35_results_2026-11-15.md"
ARMS = ("TG_single", "TG5_sport_max", "TG5_sport_mean", "TG5_context_weighted")
METRICS = ("HL-mAP", "HL-Hit1", "HL-Hitk", "HL-IoU")
OPTIONS = (
    "0: Not relevant to choosing highlights for this video's request.",
    "1: Marginal importance; at most a minor tie-breaker.",
    "2: Secondary importance; occasionally useful but not a main selection criterion.",
    "3: Important; should make a substantial contribution to highlight selection.",
    "4: Very important; should be one of the primary selection criteria.",
    "5: Essential; should strongly guide which moments are selected as highlights.",
    "U: The sampled visual context is insufficient to judge this dimension's importance.",
)
DISPLAY = {
    "outcome": "outcome/result value",
    "information": "informational value",
    "affect": "emotional/affective value",
    "kinetic": "action/kinetic value",
    "sensory": "sensory/aesthetic value",
}


def questions(row):
    """Global task relevance, not local strength, prevalence, or desired test-set weights."""
    if (
        row["dataset"] != "svhighlights"
        or row["query_condition"] != f"Highlight of this {row['sport']} video."
    ):
        raise ValueError("Expected the frozen sport-highlight request")
    common = (
        f"User request: {json.dumps(row['query_condition'])}. "
        "Use the entire sampled visual context of this video to decide the importance of a "
        "selection criterion for ranking its highlight moments. The five available criteria are "
        "outcome/result, information, emotion, action, and sensory/aesthetic value. "
        "Judge how much the specified criterion SHOULD contribute to satisfying this request, "
        "not how frequently its visual cues appear, how much screen time they occupy, or how "
        "strong one particular moment is. Consider the video's main activity and purpose. "
        "Repeated broadcast packaging or a frequently shown scene is not important just because "
        "it is frequent. Do not use an assumed fixed priority order among the five criteria. "
        "Only the provided sampled frames and actually readable text are available; do not infer "
        "unheard audio, missing speech, or unobserved actions. If the context does not support an "
        "importance judgment, choose U. This is one whole-video judgment, not a timestamp search. "
    )
    return [
        {
            "id": f"{row['key']}:context_weight:{d}",
            "task": "choice",
            "query": common
            + f"Criterion: {DISPLAY[d]}. Its existing value definition is: "
            + RULES[d]
            + ". How important should this criterion be for this video's requested highlights?",
            "options": list(OPTIONS),
        }
        for d in DIMENSIONS
    ]


def weight_decision(distributions):
    if set(distributions) != set(DIMENSIONS):
        raise ValueError("All five video-level judgments are required")
    judgments = {d: grade(distributions[d]) for d in DIMENSIONS}
    unknown = [d for d in DIMENSIONS if judgments[d]["unknown"]]
    total = sum(j["score"] for j in judgments.values() if j["score"] is not None)
    reason = "unknown_dimension" if unknown else "all_zero_importance" if total == 0 else None
    weights = (
        dict.fromkeys(DIMENSIONS, 0.2) if reason else {d: judgments[d]["score"] / total for d in DIMENSIONS}
    )
    return {
        "judgments": judgments,
        "weights": weights,
        "fallback": reason is not None,
        "fallback_reason": reason,
        "unknown_dimensions": unknown,
    }


def weighted_curve(curves, weights):
    if set(curves) != set(DIMENSIONS) or set(weights) != set(DIMENSIONS):
        raise ValueError("Require five immutable curves and five weights")
    if not all(math.isfinite(w) and 0 <= w <= 1 for w in weights.values()) or not math.isclose(
        sum(weights.values()), 1.0, abs_tol=1e-12
    ):
        raise ValueError("Weights must be finite, nonnegative, and sum to one")
    n = len(curves[DIMENSIONS[0]])
    values = {d: independent_probabilities(curves[d], n) for d in DIMENSIONS}
    # Preserve the exact old arithmetic and ties when the registered fallback applies.
    if all(w == 0.2 for w in weights.values()):
        return mean_fusion(values)
    return [sum(weights[d] * values[d][i] for d in DIMENSIONS) for i in range(n)]


def check_plan(spec):
    old = read(Path(spec["reference_root"]) / "scope.json")
    rows = spec["cases"]
    if (
        spec["version"] != VERSION
        or len(rows) != 35
        or rows != old["cases"]
        or len({r["key"] for r in rows}) != 35
    ):
        raise ValueError("Fixed35 scope or version changed")
    for field in (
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
    ):
        if spec[field] != old[field]:
            raise ValueError("Frozen model/input condition changed: " + field)
    expected = {
        "execution_authorized": True,
        "formal_new_questions": 175,
        "max_attempts": 175,
        "diagnostic_new_questions": 0,
        "retries": 0,
        "control_model_calls": 0,
        "max_logical_input_tokens": 175 * 24576,
        "max_worker_starts": 4,
        "max_concurrent_gpus": 4,
        "max_worker_seconds": 900,
        "max_gpu_seconds": 3600,
        "max_cpu_workers": 8,
    }
    if any(spec[k] != v for k, v in expected.items()):
        raise ValueError("Frozen independent budget changed")
    if spec["max_attempts_per_shard"] != [5 * sum(r["shard"] == i for r in rows) for i in range(4)]:
        raise ValueError("Shard requests differ from five judgments per video")
    if spec["prompt_spec"] != {"options": list(OPTIONS), "definitions": RULES, "display": DISPLAY}:
        raise ValueError("Frozen importance rubric changed")


def prepare(root, reference):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preparation required")
    old, done = read(reference / "scope.json"), read(reference / "complete.json")
    if (
        done["status"] != "complete"
        or done["completed"] != 35
        or file_digest(reference / "results.json") != done["results_sha256"]
    ):
        raise ValueError("Require complete sport-conditioned SVH35 reference")
    original = Path(old["reference_root"])
    root.mkdir(parents=True, exist_ok=False)
    protected = dict(read(reference / "prior_predictions.json")["files"])
    for previous in (reference, original):
        protected.update(read(previous / "prediction_freeze.json")["files"])
        protected.update(read(previous / "results.json")["cost"]["ledger_sha256"])
        for name in ("scope.json", "results.json", "complete.json", "preparation.json"):
            protected[str(previous / name)] = file_digest(previous / name)
    spec = {
        k: old[k]
        for k in (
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
            "cases",
            "source_content_hours",
        )
    }
    spec.update(
        version=VERSION,
        reference_root=str(reference),
        original_root=str(original),
        run_root=str(root),
        total_cases=35,
        reused_cases=0,
        execution_authorized=True,
        authorization="User: 同样35场SVHighlights测试上下文自适应加权；复用五维TG，仅新增视频级权重判断，其余不变",
        budget_owner="Independent SVH35 video-level weighting run; no old allowance transferred",
        formal_new_questions=175,
        diagnostic_new_questions=0,
        max_attempts=175,
        max_attempts_per_shard=[5 * sum(r["shard"] == i for r in old["cases"]) for i in range(4)],
        max_logical_input_tokens=175 * 24576,
        generated_tokens=0,
        retries=0,
        control_model_calls=0,
        max_worker_starts=4,
        max_concurrent_gpus=4,
        max_worker_seconds=900,
        max_gpu_seconds=3600,
        max_queue_seconds=3600,
        max_stall_seconds=300,
        max_cpu_workers=8,
        max_cpu_prepare_seconds=7200,
        min_free_disk_bytes=30 * 1024**3,
        prompt_spec={"options": list(OPTIONS), "definitions": RULES, "display": DISPLAY},
        reported_arms=list(ARMS),
        labels_previously_viewed=True,
        new_label_access_only_after_prediction_freeze=True,
        only_intervention="Per-video importance QA determines one five-dimensional weight vector over old TG curves",
        grade_policy="U wins ties; otherwise expected grade conditional on numeric 0..5 options",
        weight_policy="Normalize five expected grades; any U or all-zero importance gives exact old equal mean",
        cache_policy="Official Cached for all five QA; first builds prefix, four reuse it; no fresh/repeat queries",
        failure_policy="No retries or replacement; technical incomplete cases get zero metric credit in all35",
        no_new_TG_audio_L2_L3_or_rewatch=True,
    )
    check_plan(spec)
    write_json(root / "scope.json", spec)
    for name in ("model_manifest.json", "evaluation_binding.json", "svhighlights_eval.py", "selection.json"):
        shutil.copy2(reference / name, root / name)
        protected[str(reference / name)] = file_digest(reference / name)
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ("<|vision_end|>", "<|video_pad|>")]
    receipts, manifest = [], []
    for row in spec["cases"]:
        key = row["key"]
        src, dst = reference / "inputs" / key, root / "inputs" / key
        dst.mkdir(parents=True)
        for name in ("input.json", "coverage.json", "tg_contracts.json"):
            protected[str(src / name)] = file_digest(src / name)
            shutil.copy2(src / name, dst / name)
        # The existing restorer verifies exact original RGB/PTS, tensor and NPY hashes.
        protected[str(src / "cpu_complete.json")] = file_digest(src / "cpu_complete.json")
        shutil.copy2(src / "cpu_complete.json", dst / "reference_cpu_complete.json")
        record = read(dst / "input.json")
        old_contracts = read(src / "tg_contracts.json")
        contracts, qs = [], questions(row)
        for q in qs:
            batch = make_batch(processor, record, q, spec["context"])
            prefix = visual_prefix(batch["input_ids"][0].tolist(), *markers)
            prefix_sha = tensor_digest(batch["input_ids"][0, : len(prefix)])
            if (
                prefix_sha != old_contracts[0]["visual_prefix_sha256"]
                or batch["decision_tasks"].tolist() != [1]
                or batch["score_mask"].sum().item() != 7
            ):
                raise ValueError("QA changed the video prefix or option contract")
            contracts.append(
                {
                    "question": q,
                    "input_tokens": batch["input_ids"].numel(),
                    "input_ids_sha256": tensor_digest(batch["input_ids"]),
                    "score_mask_sha256": tensor_digest(batch["score_mask"]),
                    "visual_prefix_sha256": prefix_sha,
                }
            )
        write_json(dst / "qa_contracts.json", contracts)
        receipts.append(
            {
                "key": key,
                "shard": row["shard"],
                "logical_tokens": sum(c["input_tokens"] for c in contracts),
                "maximum_input_tokens": max(c["input_tokens"] for c in contracts),
            }
        )
        manifest.append({"key": key, "questions": qs})
    write_json(root / "prompt_manifest.json", {"cases": manifest})
    write_json(root / "prior_predictions.json", {"files": protected, "control_model_calls": 0})
    verify_prior(root)
    totals = [sum(r["logical_tokens"] for r in receipts if r["shard"] == i) for i in range(4)]
    maximum = max(r["maximum_input_tokens"] for r in receipts)
    if sum(totals) > spec["max_logical_input_tokens"] or maximum > spec["context"]:
        raise ValueError("Absolute input-token or context limit exceeded")
    write_json(
        root / "cpu_contracts.json",
        {
            "cases": receipts,
            "prepared": 35,
            "exact_logical_tokens_per_shard": totals,
            "exact_total_logical_tokens": sum(totals),
            "max_input_tokens": maximum,
            "same_visual_prefix": True,
            "choice_option_count": 7,
            "new_model_calls": 0,
            "gpu_allocations": 0,
        },
    )
    print(
        json.dumps(
            {"prepared": 35, "formal_QA": 175, "logical_tokens": sum(totals), "maximum_input_tokens": maximum}
        ),
        flush=True,
    )


def preprocess(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only pixel restoration")
    spec = read(root / "scope.json")
    with (root / "preprocessing_started.json").open("x") as f:
        json.dump({"pid": os.getpid(), "time": time.time()}, f)
    receipts = []
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=spec["max_cpu_workers"], mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        jobs = {pool.submit(restore_pixels, str(root), r["key"]): r["key"] for r in spec["cases"]}
        for job in concurrent.futures.as_completed(jobs, timeout=spec["max_cpu_prepare_seconds"]):
            try:
                receipts.append(job.result())
            except BaseException as exc:
                write_json(
                    root / "preprocessing_failure.json",
                    {
                        "key": jobs[job],
                        "error": repr(exc),
                        "traceback": traceback.format_exc(),
                        "new_model_calls": 0,
                        "retry": False,
                    },
                )
                for future in jobs:
                    future.cancel()
                raise
            atomic(
                root / "preprocessing_status.json",
                {
                    "prepared": len(receipts),
                    "total": 35,
                    "latest": jobs[job],
                    "time": time.time(),
                    "new_model_calls": 0,
                },
            )
            print(
                json.dumps(
                    {"restored": len(receipts), "key": jobs[job], "cpu_seconds": receipts[-1]["cpu_seconds"]}
                ),
                flush=True,
            )
    write_json(root / "pixel_restoration.json", {"prepared": 35, "cases": receipts, "gpu_allocations": 0})


def freeze(root):
    if (
        os.environ.get("CUDA_VISIBLE_DEVICES") != ""
        or read(root / "pixel_restoration.json")["prepared"] != 35
    ):
        raise RuntimeError("CPU inputs must complete before freeze")
    spec = read(root / "scope.json")
    check_plan(spec)
    verify_prior(root)
    review = read(root / "cpu_review.json")
    if not review["passed"]:
        raise ValueError("CPU review failed")
    for path, sha in review["checked_sources"].items():
        if file_digest(path) != sha:
            raise ValueError("Reviewed source changed")
    old = Path(spec["reference_root"]) / "source_snapshot/highlightjev"
    for name in (
        "official.py",
        "run.py",
        "tg_full.py",
        "tg_svh_sport.py",
        "tg_svhighlights.py",
        "contracts.py",
        "tg_m2m4_pilot.py",
        "tg_fusion_analysis.py",
    ):
        if file_digest(old / name) != file_digest(Path(__file__).parent / name):
            raise ValueError("Existing model/input/rule/evaluation code changed: " + name)
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, target / p.name)
    names = (
        "scope.json",
        "selection.json",
        "evaluation_binding.json",
        "svhighlights_eval.py",
        "model_manifest.json",
        "prior_predictions.json",
        "prompt_manifest.json",
        "cpu_contracts.json",
        "pixel_restoration.json",
        "cpu_review.json",
        "cpu_tests.log",
        "cpu_lint.log",
        "PROTOCOL.md",
        "run_pipeline.py",
    )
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
                raise ValueError("Frozen preparation/source changed: " + path)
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
        raise RuntimeError("Use the bounded queue")
    folder = root / f"shard_{index}"
    folder.mkdir(exist_ok=False)
    write_json(folder / "started.json", {"pid": os.getpid(), "time": time.time()})
    count = spec["max_attempts_per_shard"][index]
    token_limit = read(root / "cpu_contracts.json")["exact_logical_tokens_per_shard"][index]
    ledger = Ledger(
        folder / "requests.jsonl",
        None,
        {
            "max_attempts": count,
            "max_logical_input_tokens": token_limit,
            "max_worker_seconds": spec["max_worker_seconds"],
        },
    )
    backend, completed, current = None, [], None
    try:
        processor = load_processor(spec["model"])
        for row in [r for r in spec["cases"] if r["shard"] == index]:
            current = row["key"]
            atomic(
                folder / "progress.json",
                {
                    "phase": "loading_context",
                    "case": current,
                    "completed": len(completed),
                    "attempts": ledger.attempts,
                    "time": time.time(),
                },
            )
            inputs, output = root / "inputs" / current, root / "cases" / current
            output.mkdir(parents=True, exist_ok=False)
            record, contracts = read(inputs / "input.json"), read(inputs / "qa_contracts.json")
            if (
                file_digest(inputs / "pixels.npy")
                != read(inputs / "cpu_complete.json")["files"]["pixels.npy"]
            ):
                raise ValueError("Input pixels changed")
            pixels = torch.from_numpy(np.load(inputs / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Pixel tensor changed")
            if backend is None:
                backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                write_json(folder / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            ledger.backend = backend
            qs = questions(row)
            for q, c in zip(qs, contracts, strict=True):
                batch, info = backend.cpu_batch(q)
                if (
                    q != c["question"]
                    or info["input_tokens"] != c["input_tokens"]
                    or tensor_digest(batch["input_ids"]) != c["input_ids_sha256"]
                    or tensor_digest(batch["score_mask"]) != c["score_mask_sha256"]
                    or info["prefix_sha256"] != c["visual_prefix_sha256"]
                ):
                    raise ValueError("Frozen choice contract changed")
            answers = {}
            with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                for d, q in zip(DIMENSIONS, qs, strict=True):
                    atomic(
                        folder / "progress.json",
                        {
                            "phase": "importance_QA",
                            "case": current,
                            "dimension": d,
                            "completed": len(completed),
                            "attempts": ledger.attempts,
                            "time": time.time(),
                        },
                    )
                    answers[d] = list(ledger(q, "pipeline"))
                    write_json(
                        output / f"importance_{d}.json",
                        {"question": q, "probabilities": answers[d], "cache": dict(stats)},
                    )
                if stats["queries"] != 5 or stats["misses"] != 1 or stats["hits"] != 4 or stats["evictions"]:
                    raise ValueError("Unexpected official Cached lifecycle")
                cache = dict(stats)
            decision = weight_decision(answers)
            write_json(
                output / "weights.json",
                {
                    "key": current,
                    "questions": qs,
                    "option_probabilities": answers,
                    **decision,
                    "scope": "one vector for the entire video",
                    "new_TG_calls": 0,
                    "labels_accessed": False,
                },
            )
            write_json(
                output / "cache_stats.json",
                {
                    "stats": cache,
                    "prefix_sha256": backend.prefix_sha256,
                    "feature_sha256": backend.feature_sha256,
                    "feature_id": backend.feature_id,
                    "no_fresh_or_repeat_queries": True,
                },
            )
            files = ["weights.json", "cache_stats.json"] + [f"importance_{d}.json" for d in DIMENSIONS]
            write_json(
                output / "complete.json",
                {
                    "status": "complete",
                    "key": current,
                    "attempts": 5,
                    "files": {n: file_digest(output / n) for n in files},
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
        if ledger.attempts != count or ledger.successes != count or ledger.tokens != token_limit:
            raise ValueError("Complete shard differs from frozen request/token budget")
        write_json(
            folder / "complete.json",
            {
                "completed": len(completed),
                "keys": completed,
                "attempts": ledger.attempts,
                "successes": ledger.successes,
                "logical_input_tokens": ledger.tokens,
                "ledger_sha256": file_digest(ledger.path),
                "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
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
    from .full_eval import paired_cluster_interval

    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only evaluation required")
    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if any(worker_is_alive(root, e) for e in exits["exits"].values()):
        raise ValueError("Wait for all workers to exit before label access")
    verify_prior(root)
    reference, original = Path(spec["reference_root"]), Path(spec["original_root"])
    predictions, frozen, missing, weights = {}, {}, [], {}
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        control = read(original / "cases" / key / "dense.json")
        dims = read(reference / "cases" / key / "dense.json")
        predictions[key] = {
            ARMS[0]: [r["score"] for r in control[ARMS[0]]],
            **{a: [r["score"] for r in dims[a]] for a in ARMS[1:3]},
        }
        predictions[key][ARMS[3]] = None
        if not (folder / "complete.json").exists():
            missing.append(key)
            continue
        for name, sha in read(folder / "complete.json")["files"].items():
            if file_digest(folder / name) != sha:
                raise ValueError("New weights changed before freeze")
            frozen[str(folder / name)] = sha
        answer = read(folder / "weights.json")
        if answer["questions"] != questions(row):
            raise ValueError("Saved global questions changed")
        reconstructed = weight_decision(answer["option_probabilities"])
        if any(answer[k] != v for k, v in reconstructed.items()):
            raise ValueError("Saved weight conversion differs from frozen rule")
        weights[key] = answer
        old = read(reference / "cases" / key / "prediction.json")
        record = read(root / "inputs" / key / "input.json")
        if old["bounds"] != record["score_bounds"]:
            raise ValueError("Original TG timeline changed")
        curve = weighted_curve(old["dimension_probabilities"], answer["weights"])
        dense = project_svh(curve, old["bounds"], row["duration"], row["n_clips"])
        write_json(
            folder / "weighted_prediction.json",
            {
                "native_scores": curve,
                "dense": dense,
                "original_TG_prediction_sha256": file_digest(reference / "cases" / key / "prediction.json"),
                "weights_sha256": file_digest(folder / "weights.json"),
                "new_model_prediction": False,
            },
        )
        frozen[str(folder / "weighted_prediction.json")] = file_digest(folder / "weighted_prediction.json")
        predictions[key][ARMS[3]] = [r["score"] for r in dense]
        if answer["fallback"] and predictions[key][ARMS[3]] != predictions[key][ARMS[2]]:
            raise ValueError("Fallback must exactly reproduce the old mean including ties")
    write_json(
        root / "prediction_freeze.json",
        {"files": frozen, "missing": missing, "denominator": 35, "labels_opened": False, "new_TG_calls": 0},
    )
    binding = read(root / "evaluation_binding.json")
    if file_digest(binding["labels_path_for_separate_evaluation"]) != binding["labels_sha256"]:
        raise ValueError("Frozen labels changed")
    labels = {
        r["vid"]: r["saliency_scores"] for r in read(Path(binding["labels_path_for_separate_evaluation"]))
    }
    definition = importlib.util.spec_from_file_location(
        "frozen_svh_evaluation", root / "svhighlights_eval.py"
    )
    official = importlib.util.module_from_spec(definition)
    definition.loader.exec_module(official)
    per_case = {
        r["key"]: {
            a: official_metrics(official, {r["vid"]: predictions[r["key"]][a]}, labels)
            if predictions[r["key"]][a] is not None
            else dict.fromkeys(METRICS, 0.0)
            for a in ARMS
        }
        for r in spec["cases"]
    }
    old_results = read(reference / "results.json")
    for r in spec["cases"]:
        if any(per_case[r["key"]][a] != old_results["per_case"][r["key"]][a] for a in ARMS[:3]):
            raise ValueError("Reused controls did not reproduce exactly")
    groups = {
        "all35": spec["cases"],
        "old14": [r for r in spec["cases"] if r["paired14"]],
        "new21": [r for r in spec["cases"] if not r["paired14"]],
    }
    groups.update(
        {
            s: [r for r in spec["cases"] if r["sport"] == s]
            for s in sorted({r["sport"] for r in spec["cases"]})
        }
    )
    summaries = {}
    for name, rows in groups.items():
        metrics = {}
        for arm in ARMS:
            valid = [r for r in rows if predictions[r["key"]][arm] is not None]
            m = (
                official_metrics(official, {r["vid"]: predictions[r["key"]][arm] for r in valid}, labels)
                if valid
                else dict.fromkeys(METRICS, 0.0)
            )
            metrics[arm] = {k: v * len(valid) / len(rows) for k, v in m.items()}
        summaries[name] = {"n": len(rows), "metrics": metrics}
    paired = {
        a: paired_cluster_interval(
            [per_case[r["key"]][ARMS[3]]["HL-mAP"] - per_case[r["key"]][a]["HL-mAP"] for r in spec["cases"]],
            [r["source_video_id"] for r in spec["cases"]],
        )
        for a in ARMS[:3]
    }
    attempts = tokens = successes = 0
    ledger_hashes, phases = {}, Counter()
    for path in root.glob("shard_*/requests.jsonl"):
        ledger_hashes[str(path)] = file_digest(path)
        for e in (json.loads(line) for line in path.read_text().splitlines()):
            if e["question"]["task"] != "choice" or ":context_weight:" not in e["question"]["id"]:
                raise ValueError("Only new video-level weighting judgments are authorized")
            if e["status"] == "started":
                attempts += 1
                tokens += e["input_tokens"]
                phases[e["phase"]] += 1
            successes += e["status"] == "complete"
    if (
        attempts > 175
        or tokens > spec["max_logical_input_tokens"]
        or exits["gpu_seconds"] > spec["max_gpu_seconds"]
    ):
        raise ValueError("Frozen independent budget exceeded")
    result = {
        "status": "complete" if not missing else "incomplete",
        "completed": 35 - len(missing),
        "fixed_denominator": 35,
        "missing": missing,
        "groups": summaries,
        "per_case": per_case,
        "paired_weighted_minus_control_mAP": paired,
        "weights": {
            k: {
                f: v[f] for f in ("weights", "judgments", "fallback", "fallback_reason", "unknown_dimensions")
            }
            for k, v in weights.items()
        },
        "fallback_count": sum(v["fallback"] for v in weights.values()),
        "cost": {
            "attempts": attempts,
            "successes": successes,
            "logical_input_tokens": tokens,
            "generated_tokens": 0,
            "phases": dict(phases),
            "gpu_seconds": exits["gpu_seconds"],
            "worker_starts": exits["worker_starts"],
            "retries": 0,
            "ledger_sha256": ledger_hashes,
        },
        "prior_costs_separate": {"sport_TG": old_results["cost"], "original_TG": old_results["old_cost"]},
        "new_TG_calls": 0,
        "control_model_calls": 0,
        "old_outputs_unchanged": True,
        "official_all320_result": False,
        "previously_diagnosed_same35": True,
    }
    write_json(root / "results.json", result)
    report = report_text(result, root)
    (root / "REPORT.md").write_text(report)
    REPORT.write_text(report)
    verify_prior(root)
    write_json(
        root / "complete.json",
        {
            "status": result["status"],
            "completed": result["completed"],
            "results_sha256": file_digest(root / "results.json"),
            "report_sha256": file_digest(root / "REPORT.md"),
            "old_outputs_unchanged": True,
            "control_model_calls": 0,
            "new_TG_calls": 0,
        },
    )
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for p in root.rglob("*"):
        if (
            p.is_file()
            and "__pycache__" not in p.parts
            and p.suffix in (".json", ".jsonl", ".py", ".md", ".log")
        ):
            dst = ARCHIVE / p.relative_to(root)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
    print(
        json.dumps(
            {
                "completed": result["completed"],
                "all35": summaries["all35"],
                "fallback_count": result["fallback_count"],
            },
            ensure_ascii=False,
        ),
        flush=True,
    )


def report_text(result, root):
    lines = [
        "# SVHighlights35：全片上下文自适应五维加权结果",
        "",
        f"状态：{result['status']}；完成 {result['completed']}/35；未知/全零回退 {result['fallback_count']} 场。",
        "",
        "| 范围 | 方法 | mAP | Hit1 | Hitk | IoU |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for name, group in result["groups"].items():
        for arm, values in group["metrics"].items():
            lines.append(f"| {name} | {arm} | " + " | ".join(f"{values[k]:.2f}" for k in METRICS) + " |")
    lines += [
        "",
        "## 配对比较",
        "",
        "| 自适应加权相对 | mAP 差值 pp | 95% 配对区间 pp | 改善/下降/相同 |",
        "|---|---:|---|---|",
    ]
    for arm, pair in result["paired_weighted_minus_control_mAP"].items():
        lo, hi = pair["bootstrap_95ci_pp"]
        lines.append(
            f"| {arm} | {pair['mean_pp']:+.3f} | [{lo:+.3f}, {hi:+.3f}] | "
            f"{pair['improved']}/{pair['worse']}/{pair['unchanged']} |"
        )
    lines += [
        "",
        "## 权重与边界",
        "",
        "每场同一512采样帧和全片Cached上下文，新增5个0–5+U视频级重要性QA；不重算TG。",
        "重要性指对满足本视频高光任务的贡献，不是出现频率或局部强度；没有人工指定体育维度高低顺序。",
        "U为最高概率（含并列）时视为未知。任一维未知或五维全零，整场精确回退旧等权；否则归一化条件期望分。",
        "全片固定一组权重，先融合旧原生TG概率再按原重叠投影到2秒格；没有重新标定概率或修改选片器。",
        "这是既有35场的同集机制测试；此前已查看标签与失败案例。不能当作独立测试集或官方320场全量结果。",
        "本轮没有无视觉上下文的权重对照，不能单凭指标变化证明权重依赖视觉而非模型的运动类别先验。",
        "技术失败保留全35分母，给新条件零指标贡献；语义未知回退单独计数，不删样本。",
        "",
        "## 每场权重",
        "",
        "| 视频 | 结果 | 信息 | 情绪 | 动作 | 感官 | 回退 |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for key, value in result["weights"].items():
        lines.append(
            f"| {key} | "
            + " | ".join(f"{100 * value['weights'][d]:.2f}%" for d in DIMENSIONS)
            + f" | {value['fallback_reason'] or '否'} |"
        )
    cost = result["cost"]
    lines += [
        "",
        "## 成本与保存",
        "",
        f"新增QA {cost['attempts']}/175，成功 {cost['successes']}；逻辑输入token {cost['logical_input_tokens']:,}；"
        f"GPU生命周期 {cost['gpu_seconds']:.3f} 秒；worker {cost['worker_starts']}；零重试。",
        "每场首次QA在官方Cached内部构建视频前缀，随后4题复用；没有额外fresh、预热或重复问题。",
        "旧GPU缓存已释放，重新编码相同原帧属于本轮上下文构建成本；已有TG和对照模型调用为0。",
        "旧v1：630次、13,310,175逻辑token、850.454965 GPU秒；旧运动约束v2：560次、11,856,780逻辑token、750.255823 GPU秒；不合并或转移额度。",
        f"原始产物：`{root}`。",
        f"归档：`{ARCHIVE}`。",
        "本轮没有推送。",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("prepare", "preprocess", "freeze", "queue", "worker", "evaluate"))
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--shard", type=int)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.root, args.reference)
    elif args.action == "worker":
        worker(args.root, args.shard)
    elif args.action == "queue":
        from .tg_full import queue

        queue(args.root, verify_fn=verify, module="highlightjev.tg_svh_context")
    else:
        globals()[args.action](args.root)


if __name__ == "__main__":
    main()
