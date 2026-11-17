"""Whole-video Cached importance QA over frozen M2/M4 QV20 and Mr.HiSum20 TG."""

import argparse
import concurrent.futures
import json
import multiprocessing
import os
import shutil
import time
import traceback
from pathlib import Path

from .campaign import atomic, read
from .contracts import DIMENSIONS, file_digest, write_json
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .tg_full import prepare_pixels as restore_pixels
from .tg_full import verify_prior
from .tg_m2m4_pilot import visual_prefix
from .tg_svh_context import DISPLAY, OPTIONS, RULES, weight_decision

VERSION = "QV_MR_CONTEXT200_20261116_V1"
PROJECT = Path("/home/linyifei/MERIT")
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_qv_mr_context200_2026-11-16"
REPORT = PROJECT / "docs/highlightjev_qv_mr_context200_results_2026-11-16.md"
ARMS = (
    "TG_single",
    "TG5_M2M4_max",
    "TG5_M2M4_mean",
    "TG5_context_weighted",
    "outcome",
    "QA5",
    "old_kinetic",
    "old_affect",
)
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


def select_rows(rows):
    if len(rows) != 40 or len({r["key"] for r in rows}) != 40:
        raise ValueError("Require all original40 identities")
    if {r["dataset"] for r in rows} != {"qv", "mrhisum"} or any(
        sum(r["dataset"] == d for r in rows) != 20 for d in ("qv", "mrhisum")
    ):
        raise ValueError("Require the original20 cases per dataset")
    return [
        r
        | {
            "original_shard": r["shard"],
            "shard": 0 if r["dataset"] == "qv" else 1,
            "formal_questions": 5,
            "new_attempts": 5,
            "reuse_tg": False,
        }
        for r in rows
    ]


def questions(row):
    """Global task relevance, not local strength, prevalence, or desired test-set weights."""
    if not (
        (row["dataset"] == "qv" and row["query_condition"] == row["query"])
        or (row["dataset"] == "mrhisum" and row["query_condition"] == "Highlight of this video.")
    ):
        raise ValueError("Expected the unchanged QV query or generic Mr.HiSum request")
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
            "id": f"{VERSION}:{row['key']}:context_weight:{d}",
            "task": "choice",
            "query": common
            + f"Criterion: {DISPLAY[d]}. Its existing value definition is: "
            + RULES[d]
            + ". How important should this criterion be for this video's requested highlights?",
            "options": list(OPTIONS),
        }
        for d in DIMENSIONS
    ]


def check_plan(spec):
    old = read(Path(spec["reference_root"]) / "scope.json")
    if spec["version"] != VERSION or spec["cases"] != select_rows(old["cases"]):
        raise ValueError("Frozen QV20/Mr20 identities changed")
    if any(spec[f] != old[f] for f in FIELDS):
        raise ValueError("Original model/input conditions changed")
    limits = {
        "execution_authorized": True,
        "formal_new_questions": 200,
        "max_attempts": 200,
        "diagnostic_new_questions": 0,
        "retries": 0,
        "control_model_calls": 0,
        "new_TG_calls": 0,
        "max_logical_input_tokens": 200 * 24576,
        "max_worker_starts": 2,
        "max_concurrent_gpus": 2,
        "max_worker_seconds": 900,
        "max_gpu_seconds": 1800,
        "max_cpu_workers": 4,
        "max_attempts_per_shard": [100, 100],
    }
    if any(spec[k] != v for k, v in limits.items()):
        raise ValueError("Independent fixed allocation changed")
    if spec["prompt_spec"] != {"options": list(OPTIONS), "definitions": RULES, "display": DISPLAY}:
        raise ValueError("Original importance rubric changed")


def prepare(root, reference):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preparation required")
    old, done = read(reference / "scope.json"), read(reference / "complete.json")
    if (
        done["status"] != "complete"
        or done["completed"] != 40
        or file_digest(reference / "results.json") != done["results_sha256"]
    ):
        raise ValueError("Require complete frozen M2/M4 QV20/Mr20 reference")
    root.mkdir(parents=True, exist_ok=False)
    protected = dict(read(reference / "prior_predictions.json")["files"])
    protected.update(read(reference / "prediction_freeze.json")["files"])
    protected.update({str(p): file_digest(p) for p in reference.glob("shard_*/requests.jsonl")})
    for name in ("scope.json", "results.json", "complete.json", "preparation.json"):
        protected[str(reference / name)] = file_digest(reference / name)
    mean_root = Path("/ssd/linyifei/highlightjev/runs/tg_m2m4_mean_analysis_20261114_v1")
    policy_root = Path("/ssd/linyifei/highlightjev/runs/l1_tg_svh35_context_20261115_v1")
    prior_query = Path("/ssd/linyifei/highlightjev/runs/tg_query_transfer_qv20_mr20_20261116_v1")
    for previous in (mean_root, policy_root, prior_query):
        for name in ("results.json", "complete.json"):
            protected[str(previous / name)] = file_digest(previous / name)
        protected.update({str(p): file_digest(p) for p in previous.glob("shard_*/requests.jsonl")})
    if file_digest(policy_root / "source_snapshot/highlightjev/tg_svh_context.py") != file_digest(
        Path(__file__).parent / "tg_svh_context.py"
    ):
        raise ValueError("Original SVH weighting implementation changed")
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
        )
    }
    spec.update(
        version=VERSION,
        reference_root=str(reference),
        mean_reference_root=str(mean_root),
        policy_reference_root=str(policy_root),
        source_runs=old["source_runs"],
        cases=select_rows(old["cases"]),
        run_root=str(root),
        total_cases=40,
        reused_cases=0,
        execution_authorized=True,
        authorization="User: 用现在的全片上下文影响价值维度权重方案，在QV和Mr.HiSum测试；实施范围固定QV20/Mr20，旧TG复用",
        budget_owner="Independent QV20/Mr20 video-level weighting run; no old allowance transferred",
        formal_new_questions=200,
        diagnostic_new_questions=0,
        max_attempts=200,
        max_attempts_per_shard=[100, 100],
        max_logical_input_tokens=200 * 24576,
        generated_tokens=0,
        retries=0,
        control_model_calls=0,
        new_TG_calls=0,
        max_worker_starts=2,
        max_concurrent_gpus=2,
        max_worker_seconds=900,
        max_gpu_seconds=1800,
        max_queue_seconds=3600,
        max_stall_seconds=300,
        max_cpu_workers=4,
        max_cpu_prepare_seconds=3600,
        min_free_disk_bytes=30 * 1024**3,
        prompt_spec={"options": list(OPTIONS), "definitions": RULES, "display": DISPLAY},
        reported_arms=list(ARMS),
        labels_previously_viewed=True,
        new_label_access_only_after_prediction_freeze=True,
        only_intervention="Per-video importance QA determines one five-dimensional weight vector over old TG curves",
        grade_policy="U wins ties; otherwise expected grade conditional on numeric 0..5 options",
        weight_policy="Normalize five expected grades; any U or all-zero importance gives exact old equal mean",
        cache_policy="Official Cached for all five QA; first builds prefix, four reuse it; no fresh/repeat queries",
        failure_policy="No retries or replacement; technical incomplete cases get zero metric credit in each dataset full20",
        no_new_TG_audio_L2_L3_or_rewatch=True,
    )
    check_plan(spec)
    write_json(root / "scope.json", spec)
    for name in ("model_manifest.json", "evaluation_binding.json", "metric_sources.json"):
        shutil.copy2(reference / name, root / name)
        protected[str(reference / name)] = file_digest(reference / name)
    write_json(
        root / "selection.json",
        {
            "rule": "All original QV20 and Mr20 in their original order; no metric selection",
            "cases": spec["cases"],
        },
    )
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ("<|vision_end|>", "<|video_pad|>")]
    receipts, manifest = [], []
    for row in spec["cases"]:
        key = row["key"]
        src, dst = reference / "inputs" / key, root / "inputs" / key
        dst.mkdir(parents=True)
        for name in ("input.json", "tg5_contracts.json"):
            protected[str(src / name)] = file_digest(src / name)
            shutil.copy2(src / name, dst / name)
        # The existing restorer verifies exact original RGB/PTS, tensor and NPY hashes.
        protected[str(src / "cpu_complete.json")] = file_digest(src / "cpu_complete.json")
        shutil.copy2(src / "cpu_complete.json", dst / "reference_cpu_complete.json")
        record = read(dst / "input.json")
        old_contracts = read(src / "tg5_contracts.json")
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
    totals = [sum(r["logical_tokens"] for r in receipts if r["shard"] == i) for i in range(2)]
    maximum = max(r["maximum_input_tokens"] for r in receipts)
    if sum(totals) > spec["max_logical_input_tokens"] or maximum > spec["context"]:
        raise ValueError("Absolute input-token or context limit exceeded")
    write_json(
        root / "cpu_contracts.json",
        {
            "cases": receipts,
            "prepared": 40,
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
            {"prepared": 40, "formal_QA": 200, "logical_tokens": sum(totals), "maximum_input_tokens": maximum}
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
                    "total": 40,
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
    write_json(root / "pixel_restoration.json", {"prepared": 40, "cases": receipts, "gpu_allocations": 0})


def freeze(root):
    if (
        os.environ.get("CUDA_VISIBLE_DEVICES") != ""
        or read(root / "pixel_restoration.json")["prepared"] != 40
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
        "contracts.py",
        "tg_m2m4_pilot.py",
    ):
        if file_digest(old / name) != file_digest(Path(__file__).parent / name):
            raise ValueError("Existing model/input/rule/evaluation code changed: " + name)
    # The M2/M4 run predates its mean-fusion reporting adapter. Pin both
    # weighting helpers to the subsequent, already-executed SVH policy snapshot.
    for name in ("tg_svh_context.py", "tg_fusion_analysis.py"):
        policy_source = Path(spec["policy_reference_root"]) / "source_snapshot/highlightjev" / name
        if file_digest(policy_source) != file_digest(Path(__file__).parent / name):
            raise ValueError("Frozen SVH weighting/fusion helper changed: " + name)
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, target / p.name)
    names = (
        "scope.json",
        "selection.json",
        "evaluation_binding.json",
        "metric_sources.json",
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
        "source_alignment_review.json",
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
                    "scope": "one vector for the entire video and this fixed user query",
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
    from .qv_mr_context_analysis import evaluate as run_evaluation

    return run_evaluation(root)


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

        queue(args.root, verify_fn=verify, module="highlightjev.tg_qv_mr_context")
    else:
        globals()[args.action](args.root)


if __name__ == "__main__":
    main()
