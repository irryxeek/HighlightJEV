"""Fixed QV20 and Mr.HiSum20 query-expression diagnostic, four queries each."""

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
from .contracts import file_digest, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .tg_full import prepare_pixels as restore_pixels
from .tg_full import verify_prior
from .tg_m2m4_pilot import visual_prefix
from .tg_pilot import TGBackend, independent_probabilities, project_curve

VERSION = "QV_MR_QUERY160_20261116_V1"
PROJECT = Path("/home/linyifei/MERIT")
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_qv_mr_query160_2026-11-16"
REPORT = PROJECT / "docs/highlightjev_qv_mr_query160_results_2026-11-16.md"
NEW_ARMS = ("short_kinetic", "short_affect", "event_kinetic", "event_affect")
OLD_ARMS = ("TG_single", "old_kinetic", "old_affect", "TG5_M2M4_max", "TG5_M2M4_mean", "QA5")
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
    "kinetic": "locate skilled, difficult, risky, fast, impactful or meaningfully completed actions worth watching on their own; motion, routine preparation and transitions alone are insufficient.",
    "affect": "locate clearly triggered, visible emotional reactions worth watching on their own, with a visible connection to the triggering event; an isolated reacting person or routine social expression is insufficient.",
}
EVENTS = {
    "kinetic": "a person uses their hands or a tool to cut, shape, assemble or visibly transform an object; completes a demonstrated physical movement; or makes a contested throw, catch, strike or save in a game.",
    "affect": "a person visibly laughs, cries, gasps, jumps, claps or embraces someone immediately after a visibly connected event; routine polite smiles or reactions unrelated to that event do not qualify.",
}
SAFE = " Use only visible sampled evidence; do not infer unheard audio or unobserved actions."


def select_rows(rows):
    if len(rows) != 40 or len({r["key"] for r in rows}) != 40:
        raise ValueError("Require all original forty identities")
    if {r["dataset"] for r in rows} != {"qv", "mrhisum"} or any(
        sum(r["dataset"] == ds for r in rows) != 20 for ds in ("qv", "mrhisum")
    ):
        raise ValueError("Require the original QV20 and Mr.HiSum20")
    return [
        r
        | {
            "original_shard": r["shard"],
            "shard": 0 if r["dataset"] == "qv" else 1,
            "formal_questions": 4,
            "new_attempts": 4,
            "reuse_tg": False,
        }
        for r in rows
    ]


def questions(row):
    if row["dataset"] == "qv" and row["query_condition"] == row["query"]:
        prefix = f"Within moments satisfying the user request {json.dumps(row['query'])}, "
    elif row["dataset"] == "mrhisum" and row["query_condition"] == "Highlight of this video.":
        prefix = "Within this video, "
    else:
        raise ValueError("Unexpected query or dataset condition")
    result = []
    for arm in NEW_ARMS:
        form, dimension = arm.split("_", 1)
        body = SHORT[dimension] if form == "short" else "locate moments where " + EVENTS[dimension]
        result.append(
            {"id": f"{VERSION}:{row['key']}:{arm}", "task": "grounding", "query": prefix + body + SAFE}
        )
    return result


def check_plan(spec):
    old = read(Path(spec["reference_root"]) / "scope.json")
    if spec["version"] != VERSION or spec["cases"] != select_rows(old["cases"]):
        raise ValueError("Frozen query160 selection changed")
    if any(spec[f] != old[f] for f in FIELDS):
        raise ValueError("Model or input condition changed")
    limits = {
        "execution_authorized": True,
        "formal_new_questions": 160,
        "max_attempts": 160,
        "diagnostic_new_questions": 0,
        "retries": 0,
        "control_model_calls": 0,
        "max_logical_input_tokens": 160 * 24576,
        "max_worker_starts": 2,
        "max_concurrent_gpus": 2,
        "max_worker_seconds": 900,
        "max_gpu_seconds": 1800,
        "max_attempts_per_shard": [80, 80],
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
        or done["completed"] != 40
        or file_digest(reference / "results.json") != done["results_sha256"]
    ):
        raise ValueError("Complete immutable QV20 and MR20 reference required")
    root.mkdir(parents=True, exist_ok=False)
    rows = select_rows(old["cases"])
    spec = {f: old[f] for f in FIELDS}
    spec.update(
        version=VERSION,
        reference_root=str(reference),
        mean_reference_root="/ssd/linyifei/highlightjev/runs/tg_m2m4_mean_analysis_20261114_v1",
        source_runs=old["source_runs"],
        run_root=str(root),
        cases=rows,
        total_cases=40,
        reused_cases=0,
        execution_authorized=True,
        authorization="User: 在mrhisum和qv上也测试一下；沿用固定QV20和Mr.HiSum20，每条4个新TG查询，旧结果复用",
        budget_owner="Independent 160-query task allocation; no old quota transfer",
        formal_new_questions=160,
        max_attempts=160,
        diagnostic_new_questions=0,
        max_attempts_per_shard=[80, 80],
        max_logical_input_tokens=160 * 24576,
        generated_tokens=0,
        retries=0,
        control_model_calls=0,
        max_worker_starts=2,
        max_concurrent_gpus=2,
        max_worker_seconds=900,
        max_gpu_seconds=1800,
        max_queue_seconds=3600,
        max_stall_seconds=300,
        max_cpu_workers=4,
        max_cpu_prepare_seconds=3600,
        min_free_disk_bytes=30 * 1024**3,
        prompt_spec={"short": SHORT, "events": EVENTS, "safety": SAFE},
        selection_rule="All original fixed QV20/Mr.HiSum20 in the original order; no metric-based selection or filtering",
        labels_previously_viewed=True,
        complementarity_changes_prompts=False,
        evaluation_new_predictions_after_all_workers_exit=True,
        intervention="Query wording only; short compresses rules, event narrows event coverage",
        cache_policy="Official video_cache: first formal query builds prefix and uses cached suffix path; next three hit; no fresh/warmup/repeat query",
        failure_policy="Zero retries; full20 per-dataset denominator; incomplete case zero new metric contribution; retain raw partial results",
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
    protected.update({str(p): file_digest(p) for p in reference.glob("shard_*/requests.jsonl")})
    mean_root = Path(spec["mean_reference_root"])
    for name in ("results.json", "complete.json", "source_snapshot.py"):
        protected[str(mean_root / name)] = file_digest(mean_root / name)
    for name in ("model_manifest.json", "evaluation_binding.json", "metric_sources.json"):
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
            ("cpu_complete.json", "reference_cpu_complete.json"),
        ):
            shutil.copy2(src / name, dst / dest)
            protected[str(src / name)] = file_digest(src / name)
        record = read(dst / "input.json")
        before = read(src / "tg5_contracts.json")[0]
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
            "prepared": 40,
            "exact_logical_tokens_per_shard": totals,
            "exact_total_logical_tokens": sum(totals),
            "same_visual_prefix_and_score_mask": True,
            "new_model_calls": 0,
            "gpu_allocations": 0,
        },
    )
    print(
        {"prepared": 40, "new_queries": 160, "tokens": sum(totals), "keys": [r["key"] for r in rows]},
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
                    "total": 40,
                    "latest": jobs[future],
                    "time": time.time(),
                    "new_model_calls": 0,
                },
            )
            print({"restored": len(receipts), "key": jobs[future]}, flush=True)
    write_json(root / "pixel_restoration.json", {"prepared": 40, "cases": receipts, "gpu_allocations": 0})


def freeze(root):
    if (
        os.environ.get("CUDA_VISIBLE_DEVICES") != ""
        or read(root / "pixel_restoration.json")["prepared"] != 40
    ):
        raise ValueError("CPU input restoration incomplete")
    check_plan(read(root / "scope.json"))
    verify_prior(root)
    if read(root / "complementarity40/complete.json")["completed"] != 40:
        raise ValueError("Finish offline complementarity before new inference")
    review = read(root / "cpu_review.json")
    if not review["passed"]:
        raise ValueError("CPU review failed")
    for name, sha in review["checked_sources"].items():
        if file_digest(name) != sha:
            raise ValueError("Reviewed source changed: " + name)
    for name in ("official.py", "run.py", "tg_pilot.py", "contracts.py"):
        if file_digest(
            Path(read(root / "scope.json")["reference_root"]) / "source_snapshot/highlightjev" / name
        ) != file_digest(Path(__file__).parent / name):
            raise ValueError("Original native inference source changed: " + name)
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, target / p.name)
    names = [
        "scope.json",
        "selection.json",
        "prompt_manifest.json",
        "evaluation_binding.json",
        "metric_sources.json",
        "model_manifest.json",
        "prior_predictions.json",
        "cpu_contracts.json",
        "pixel_restoration.json",
        "cpu_review.json",
        "cpu_tests.log",
        "cpu_lint.log",
        "PROTOCOL.md",
        "run_pipeline.py",
        "complementarity40/complete.json",
        "complementarity40/analysis.json",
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
        {
            "max_attempts": count,
            "max_logical_input_tokens": tokens,
            "max_worker_seconds": spec["max_worker_seconds"],
        },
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
                    a: project_curve(
                        p, record["score_bounds"], row["annotation_duration"], row["grid_seconds"]
                    )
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
    from .query_transfer_analysis import evaluate as evaluate_predictions

    return evaluate_predictions(root)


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
        from .query_transfer_analysis import complementarity

        complementarity(args.root)
    elif args.action == "queue":
        from .tg_full import queue

        queue(args.root, verify_fn=verify, module="highlightjev.tg_query_transfer")
    elif args.action == "worker":
        worker(args.root, args.shard)
    else:
        globals()[args.action](args.root)


if __name__ == "__main__":
    main()
