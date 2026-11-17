"""Full available QV/Mr.HiSum QA fusion; only missing global weights use a model."""

import argparse
import concurrent.futures
import multiprocessing
import os
import shutil
import time
import traceback
from collections import Counter
from pathlib import Path

from .campaign import atomic, read
from .contracts import DIMENSIONS, file_digest, write_json
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .qa_svh_pilot import aggregate_cell
from .tg_full import assign_shards, prepare_pixels, verify_prior
from .tg_m2m4_pilot import visual_prefix
from .tg_qv_mr_context import FIELDS, questions
from .tg_svh_context import weight_decision

VERSION = "QA_WEIGHTED_FULL_20261117_V1"
PROJECT = Path("/home/linyifei/MERIT")
RUNS = Path("/ssd/linyifei/highlightjev/runs")
REFERENCE = PROJECT / "docs/artifacts/highlightjev_qa_dimension_metrics_full_2026-11-17/v1"
WEIGHT_REFERENCE = RUNS / "tg_context_qv20_mr20_20261116_v1"
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_qa_weighted_full_2026-11-17/v1"
REPORT = PROJECT / "docs/highlightjev_qa_weighted_full_results_2026-11-17.md"
PROTOCOL = PROJECT / "docs/highlightjev_qa_weighted_full_protocol_2026-11-17.md"
ARMS = ("QA5_max", "QA5_mean", "QA5_context_weighted", "TG_single")
PRIMARY = "QA5_context_weighted"


def select_rows(rows, reused):
    if len(rows) != 3438 or Counter(r["dataset"] for r in rows) != {"qv": 1550, "mrhisum": 1888}:
        raise ValueError("Full QV val1550 and available Mr test1888 required")
    if len(reused) != 40 or Counter(r["dataset"] for r in rows if r["key"] in reused) != {
        "qv": 20,
        "mrhisum": 20,
    }:
        raise ValueError("Reuse exactly the old twenty weights per dataset")
    return [
        r
        | {
            "reuse_weight": r["reuse_tg"],
            "new_attempts": 0 if r["reuse_tg"] else 5,
            "original_formal_questions": r.get("formal_questions"),
            "formal_questions": 0 if r["reuse_tg"] else 5,
        }
        for r in assign_shards(rows, reused, count=4)
    ]


def check_plan(spec):
    expected_rows = select_rows(
        read(REFERENCE / "scope.json")["cases"],
        {r["key"] for r in read(WEIGHT_REFERENCE / "scope.json")["cases"]},
    )
    if spec["version"] != VERSION or spec["cases"] != expected_rows:
        raise ValueError("Frozen full case list, order or reuse changed")
    old = read(WEIGHT_REFERENCE / "scope.json")
    if any(spec[f] != old[f] for f in FIELDS):
        raise ValueError("Original model or input setting changed")
    limits = {
        "execution_authorized": True,
        "total_cases": 3438,
        "reused_cases": 40,
        "formal_new_questions": 16990,
        "max_attempts": 16990,
        "max_logical_input_tokens": 417546240,
        "retries": 0,
        "diagnostic_new_questions": 0,
        "new_local_QA_calls": 0,
        "new_TG_calls": 0,
        "max_worker_starts": 4,
        "max_concurrent_gpus": 4,
        "max_worker_seconds": 10800,
        "max_gpu_seconds": 43200,
    }
    if any(spec[k] != v for k, v in limits.items()):
        raise ValueError("Independent full-weight run limit changed")
    if spec["max_attempts_per_shard"] != [5 * sum(r["shard"] == i for r in expected_rows) for i in range(4)]:
        raise ValueError("Wrong per-shard request limits")


def window_scores(window, decision):
    result = aggregate_cell(
        {d: window["dimensions"][d]["probabilities"] for d in DIMENSIONS}, decision["weights"]
    )
    if result["judgments"] != window["dimensions"] or window["status"] != "complete":
        raise ValueError("Original local QA judgment changed")
    values = result["scores_0_to_5"]
    # Unknown global importance means exact equal averaging, including ties.
    if decision["fallback"]:
        values[PRIMARY] = values["QA5_mean"]
    if values["QA5_max"] != window["score"]:
        raise ValueError("Original maximum changed")
    return values


def prepare(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preparation required")
    root.mkdir(parents=True, exist_ok=False)
    prior = dict(read(REFERENCE / "source_hashes_before.json"))
    for path in (
        REFERENCE / "scope.json",
        REFERENCE / "results.json",
        REFERENCE / "verification_receipt.json",
    ):
        prior[str(path)] = file_digest(path)
    weights_spec = read(WEIGHT_REFERENCE / "scope.json")
    weight_done = read(WEIGHT_REFERENCE / "complete.json")
    if (
        weight_done["status"] != "complete"
        or file_digest(WEIGHT_REFERENCE / "results.json") != weight_done["results_sha256"]
    ):
        raise ValueError("Old forty weight results incomplete or changed")
    for name in ("scope.json", "results.json", "complete.json"):
        prior[str(WEIGHT_REFERENCE / name)] = file_digest(WEIGHT_REFERENCE / name)
    for path in WEIGHT_REFERENCE.glob("shard_*/requests.jsonl"):
        prior[str(path)] = file_digest(path)
    reused = {r["key"] for r in weights_spec["cases"]}
    rows = select_rows(read(REFERENCE / "scope.json")["cases"], reused)
    spec = {f: weights_spec[f] for f in FIELDS}
    spec.update(
        version=VERSION,
        cases=rows,
        total_cases=3438,
        reused_cases=40,
        source_runs=read(REFERENCE / "scope.json")["source_runs"],
        reference_root=str(REFERENCE),
        weight_reference_root=str(WEIGHT_REFERENCE),
        execution_authorized=True,
        authorization="User: 用五维加权QA在全量测试集上试验一下",
        budget_owner="Independent full QA global-weight run; no old balances transferred",
        formal_new_questions=16990,
        max_attempts=16990,
        retries=0,
        max_attempts_per_shard=[5 * sum(r["shard"] == i for r in rows) for i in range(4)],
        max_logical_input_tokens=417546240,
        generated_tokens=0,
        diagnostic_new_questions=0,
        new_local_QA_calls=0,
        new_TG_calls=0,
        max_worker_starts=4,
        max_concurrent_gpus=4,
        max_worker_seconds=10800,
        max_gpu_seconds=43200,
        max_queue_seconds=3600,
        max_stall_seconds=600,
        cpu_timeout_seconds=300,
        min_free_disk_bytes=30 * 1024**3,
        labels_previously_viewed=True,
        official_mr_test=2000,
        unavailable_mr_videos=112,
        weight_policy="Same old global importance questions, 0..5/U expectation and normalization; any U/all zero gives exact equal mean",
        local_unknown_policy="Exclude U dimensions and renormalize known weight mass; all unknown/zero known mass stays null, exporter -1",
        local_QA_policy="Original 3-second, 0..5/U seven-choice scores unchanged; not conditional 0..4 QA",
        failure_policy="Zero retries; stop on technical failure; missing new condition gets zero metric credit, never dropped",
        observed_input_policy="Exact original pixels/PTS and prefixes, CPU streaming restore plus bounded one-video prefetch",
        cache_policy="Official five independent choice branches, one miss/four hits per video-query; no fresh/repeat calls",
    )
    check_plan(spec)
    write_json(root / "scope.json", spec)
    shutil.copy2(PROTOCOL, root / "PROTOCOL.md")
    for name in ("model_manifest.json", "evaluation_binding.json", "metric_sources.json"):
        shutil.copy2(WEIGHT_REFERENCE / name, root / name)
    for name in ("cpu_review.json", "cpu_tests.log", "cpu_lint.log"):
        shutil.copy2(ARCHIVE / name, root / name)
    # Pin the already executed importance and aggregation definitions.
    for name in ("tg_qv_mr_context.py", "tg_svh_context.py", "qa_svh_pilot.py", "official.py", "run.py"):
        if file_digest(Path(__file__).parent / name) != file_digest(
            WEIGHT_REFERENCE / "source_snapshot/highlightjev" / name
        ):
            raise ValueError("Existing inference/fusion definition changed: " + name)
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ("<|vision_end|>", "<|video_pad|>")]
    receipts = []
    for index, row in enumerate(rows, 1):
        key = row["key"]
        src, dst = Path(row["qa_input_source"]), root / "inputs" / key
        dst.mkdir(parents=True)
        for source_name, target in (
            ("input.json", "input.json"),
            ("cpu_complete.json", "reference_cpu_complete.json"),
        ):
            prior[str(src / source_name)] = file_digest(src / source_name)
            shutil.copy2(src / source_name, dst / target)
        record = read(dst / "input.json")
        if (
            file_digest(dst / "input.json")
            != read(dst / "reference_cpu_complete.json")["files"]["input.json"]
        ):
            raise ValueError("Historical input record changed: " + key)
        qs = questions(row)
        if row["reuse_weight"]:
            old_input = WEIGHT_REFERENCE / "inputs" / key / "input.json"
            if file_digest(old_input) != file_digest(dst / "input.json"):
                raise ValueError("Cannot reuse weights with changed input: " + key)
            old = WEIGHT_REFERENCE / "cases" / key
            done, answer = read(old / "complete.json"), read(old / "weights.json")
            decision = weight_decision(answer["option_probabilities"])
            if answer["questions"] != qs or any(answer[k] != v for k, v in decision.items()):
                raise ValueError("Old importance output/query differs: " + key)
            output = root / "cases" / key
            output.mkdir(parents=True)
            # Keep old complete and every raw answer as provenance, not new calls.
            for name, sha in done["files"].items():
                if file_digest(old / name) != sha:
                    raise ValueError("Historical weight artifact changed")
                prior[str(old / name)] = sha
                shutil.copy2(old / name, output / name)
            prior[str(old / "complete.json")] = file_digest(old / "complete.json")
            shutil.copy2(old / "complete.json", output / "reference_complete.json")
            write_json(
                output / "reuse.json",
                {"source": str(old), "new_model_calls": 0, "same_questions_and_pixels": True},
            )
            names = [p.name for p in output.iterdir()]
            write_json(
                output / "complete.json",
                {
                    "status": "complete",
                    "key": key,
                    "reused": True,
                    "new_attempts": 0,
                    "files": {n: file_digest(output / n) for n in names},
                },
            )
            continue
        # Compare the video prefix against an actual original local-QA contract.
        original_questions = read(src / "questions.json")
        original_contract = read(src / "input_contract.json")[0]
        original = make_batch(processor, record, original_questions[0]["question"], spec["context"])
        if tensor_digest(original["input_ids"]) != original_contract["input_ids_sha256"]:
            raise ValueError("Original local-QA input tokens changed: " + key)
        prefix = visual_prefix(original["input_ids"][0].tolist(), *markers)
        prefix_sha = tensor_digest(original["input_ids"][0, : len(prefix)])
        contracts = []
        for q in qs:
            batch = make_batch(processor, record, q, spec["context"])
            new_prefix = visual_prefix(batch["input_ids"][0].tolist(), *markers)
            new_sha = tensor_digest(batch["input_ids"][0, : len(new_prefix)])
            if (
                new_sha != prefix_sha
                or batch["decision_tasks"].tolist() != [1]
                or batch["score_mask"].sum().item() != 7
            ):
                raise ValueError("Global QA prefix/option contract changed")
            contracts.append(
                {
                    "question": q,
                    "input_tokens": batch["input_ids"].numel(),
                    "input_ids_sha256": tensor_digest(batch["input_ids"]),
                    "score_mask_sha256": tensor_digest(batch["score_mask"]),
                    "visual_prefix_sha256": new_sha,
                }
            )
        write_json(dst / "qa_contracts.json", contracts)
        receipts.append(
            {
                "key": key,
                "shard": row["shard"],
                "logical_tokens": sum(c["input_tokens"] for c in contracts),
                "max_input_tokens": max(c["input_tokens"] for c in contracts),
            }
        )
        if index % 100 == 0 or index == len(rows):
            atomic(
                root / "preparing_status.json",
                {
                    "phase": "cpu_contracts",
                    "processed": index,
                    "total": len(rows),
                    "new_model_calls": 0,
                    "time": time.time(),
                },
            )
            print(f"CPU contracts {index}/{len(rows)}", flush=True)
    totals = [sum(r["logical_tokens"] for r in receipts if r["shard"] == i) for i in range(4)]
    if (
        len(receipts) != 3398
        or sum(totals) > spec["max_logical_input_tokens"]
        or max(r["max_input_tokens"] for r in receipts) > spec["context"]
    ):
        raise ValueError("Full request/context budget invalid")
    write_json(
        root / "cpu_contracts.json",
        {
            "cases": receipts,
            "prepared": len(rows),
            "reused": 40,
            "exact_logical_tokens_per_shard": totals,
            "exact_total_logical_tokens": sum(totals),
            "max_input_tokens": max(r["max_input_tokens"] for r in receipts),
            "new_model_calls": 0,
        },
    )
    write_json(root / "prior_predictions.json", {"files": prior})
    verify_prior(root)


def preflight(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preflight")
    spec = read(root / "scope.json")
    # One original case per shard, fixed by order, without labels or model calls.
    rows = [next(r for r in spec["cases"] if r["shard"] == i) for i in range(4)]
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=4, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        results = list(pool.map(prepare_pixels, [str(root)] * 4, [r["key"] for r in rows]))
    write_json(root / "preflight.json", {"passed": True, "cases": results, "new_model_calls": 0})


def freeze(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or not read(root / "preflight.json")["passed"]:
        raise RuntimeError("Completed CPU preflight required")
    check_plan(read(root / "scope.json"))
    review = read(root / "cpu_review.json")
    if not review["passed"] or any(file_digest(p) != sha for p, sha in review["checked_sources"].items()):
        raise ValueError("Reviewed implementation changed")
    verify_prior(root)
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for source in Path(__file__).parent.glob("*.py"):
        shutil.copy2(source, target / source.name)
    names = (
        "scope.json",
        "model_manifest.json",
        "evaluation_binding.json",
        "metric_sources.json",
        "cpu_contracts.json",
        "prior_predictions.json",
        "PROTOCOL.md",
        "cpu_review.json",
        "cpu_tests.log",
        "cpu_lint.log",
        "preflight.json",
    )
    files = {name: file_digest(root / name) for name in names}
    for path in (root / "inputs").rglob("*.json"):
        if path.name != "cpu_complete.json":
            files[str(path.relative_to(root))] = file_digest(path)
    write_json(
        root / "preparation.json",
        {
            "files": files,
            "new_model_calls": 0,
            "sources": {str(p.relative_to(root)): file_digest(p) for p in target.glob("*.py")},
        },
    )


def verify(root):
    for group in ("files", "sources"):
        for name, sha in read(root / "preparation.json")[group].items():
            if file_digest(root / name) != sha:
                raise ValueError("Frozen preparation changed: " + name)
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
        raise RuntimeError("Use bounded queue")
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
    rows = [r for r in spec["cases"] if r["shard"] == index and not r["reuse_weight"]]
    pool = concurrent.futures.ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    )
    backend, completed, current = None, [], None
    try:
        processor = load_processor(spec["model"])
        future = pool.submit(prepare_pixels, str(root), rows[0]["key"])
        for i, row in enumerate(rows):
            current = row["key"]
            atomic(
                folder / "progress.json",
                {
                    "phase": "cpu_input",
                    "case": current,
                    "completed": len(completed),
                    "total": len(rows),
                    "attempts": ledger.attempts,
                    "time": time.time(),
                },
            )
            future.result(timeout=spec["cpu_timeout_seconds"])
            if i + 1 < len(rows):
                future = pool.submit(prepare_pixels, str(root), rows[i + 1]["key"])
            inputs, output = root / "inputs" / current, root / "cases" / current
            output.mkdir(parents=True, exist_ok=False)
            record, contracts = read(inputs / "input.json"), read(inputs / "qa_contracts.json")
            if (
                file_digest(inputs / "pixels.npy")
                != read(inputs / "cpu_complete.json")["files"]["pixels.npy"]
            ):
                raise ValueError("Restored pixel bytes changed")
            pixels = torch.from_numpy(np.load(inputs / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Restored pixel tensor changed")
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
                    raise ValueError("Frozen global-QA contract changed")
            answers = {}
            with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                for dimension, q in zip(DIMENSIONS, qs, strict=True):
                    atomic(
                        folder / "progress.json",
                        {
                            "phase": "importance_QA",
                            "case": current,
                            "dimension": dimension,
                            "completed": len(completed),
                            "total": len(rows),
                            "attempts": ledger.attempts,
                            "time": time.time(),
                        },
                    )
                    answers[dimension] = list(ledger(q, "pipeline"))
                    write_json(
                        output / f"importance_{dimension}.json",
                        {"question": q, "probabilities": answers[dimension], "cache": dict(stats)},
                    )
                if stats["queries"] != 5 or stats["misses"] != 1 or stats["hits"] != 4 or stats["evictions"]:
                    raise ValueError("Official cache lifecycle changed")
                cache = dict(stats)
            decision = weight_decision(answers)
            write_json(
                output / "weights.json",
                {
                    "key": current,
                    "questions": qs,
                    "option_probabilities": answers,
                    **decision,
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
                },
            )
            names = ["weights.json", "cache_stats.json"] + [f"importance_{d}.json" for d in DIMENSIONS]
            write_json(
                output / "complete.json",
                {
                    "status": "complete",
                    "key": current,
                    "new_attempts": 5,
                    "files": {n: file_digest(output / n) for n in names},
                },
            )
            release_new_pixels(root, current)
            completed.append(current)
            ledger.answers.clear()
        if ledger.attempts != count or ledger.successes != count or ledger.tokens != tokens:
            raise ValueError("Full shard request/token accounting differs")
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
        atomic(
            folder / "progress.json",
            {
                "phase": "complete",
                "completed": len(completed),
                "total": len(rows),
                "attempts": ledger.attempts,
                "time": time.time(),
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
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def evaluate(root):
    from .qa_weighted_full_analysis import evaluate as run_evaluation

    return run_evaluation(root)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("prepare", "preflight", "freeze", "queue", "worker", "evaluate"))
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--shard", type=int)
    args = parser.parse_args()
    if args.action == "worker":
        worker(args.root, args.shard)
    elif args.action == "queue":
        from .tg_full import queue

        queue(args.root, verify_fn=verify, module="highlightjev.qa_weighted_full")
    else:
        globals()[args.action](args.root)


if __name__ == "__main__":
    main()
