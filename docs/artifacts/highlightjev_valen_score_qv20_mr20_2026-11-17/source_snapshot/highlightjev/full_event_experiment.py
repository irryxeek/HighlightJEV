"""Full-timeline segmentation, preference scheduling, then first local scoring; no L1 selection."""

import argparse
import concurrent.futures
import json
import multiprocessing
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

from .campaign import atomic, read
from .contracts import digest, file_digest, write_json
from .full_event_core import (
    VERSION,
    assemble_partition,
    build_score_plan,
    export_scores,
    initial_plan,
    rank_events,
)
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .run import Ledger
from .tg_full import verify_prior
from .tg_m2m4_pilot import visual_prefix

PROJECT = Path("/home/linyifei/MERIT")
RUNS = Path("/ssd/linyifei/highlightjev/runs")
REFERENCE = RUNS / "event_context_qv20_mr20_20261117_v1"
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_full_event_first_qv20_mr20_2026-11-17/v1"
PROTOCOL = PROJECT / "docs/highlightjev_full_event_first_qv20_mr20_protocol_2026-11-17.md"
IDENTITY = (
    "key",
    "dataset",
    "qid",
    "vid",
    "query",
    "query_condition",
    "duration",
    "annotation_duration",
    "video_path",
    "media_sha256",
    "grid_seconds",
    "source_video",
)
SETTINGS = (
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
    "source_runs",
)


def scope_rows(old):
    counts, result = {"qv": 0, "mrhisum": 0}, []
    for previous in old["cases"]:
        ds = previous["dataset"]
        row = {k: previous[k] for k in IDENTITY if k in previous}
        row["shard"] = (0 if ds == "qv" else 2) + counts[ds] % 2
        counts[ds] += 1
        plan = initial_plan(row)
        row.update(
            partition_calls=len(plan["questions"]),
            score_calls=plan["score_calls"],
            max_comparison_calls=plan["max_comparison_calls"],
            max_attempts=plan["max_attempts"],
        )
        result.append(row)
    if counts != {"qv": 20, "mrhisum": 20}:
        raise ValueError("Exactly the original twenty cases per dataset are required")
    return result


def check_plan(spec):
    old = read(REFERENCE / "scope.json")
    rows = scope_rows(old)
    limits = {
        "version": VERSION,
        "execution_authorized": True,
        "selection_policy": "all_timeline_no_old_local_scores",
        "total_cases": 40,
        "max_attempts": 36772,
        "max_logical_input_tokens": 903708672,
        "max_worker_starts": 4,
        "max_concurrent_gpus": 4,
        "max_worker_seconds": 3600,
        "max_gpu_seconds": 14400,
        "retries": 0,
        "score_calls": 11545,
        "partition_calls": 2269,
        "max_comparison_calls": 22958,
    }
    if any(spec[k] != v for k, v in limits.items()) or spec["cases"] != rows:
        raise ValueError("Full-timeline scope, identity, or independent limits changed")
    if any(spec[k] != old[k] for k in SETTINGS):
        raise ValueError("Original model or video processing changed")
    if spec["max_attempts_per_shard"] != [
        sum(r["max_attempts"] for r in rows if r["shard"] == i) for i in range(4)
    ]:
        raise ValueError("Shard budget changed")


def prepare(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preparation required")
    root.mkdir(parents=True, exist_ok=False)
    old = read(REFERENCE / "scope.json")
    done = read(REFERENCE / "complete.json")
    if done["status"] != "complete" or file_digest(REFERENCE / "results.json") != done["results_sha256"]:
        raise ValueError("Existing paired control is incomplete or changed")
    rows = scope_rows(old)
    prior = dict(read(REFERENCE / "prior_predictions.json")["files"])

    def protect(p):
        prior[str(p)] = file_digest(p)

    for p in REFERENCE.glob("shard_*/requests.jsonl"):
        protect(p)
    for name in (
        "scope.json",
        "results.json",
        "complete.json",
        "frozen_curves.json",
        "all_workers_exited.json",
    ):
        protect(REFERENCE / name)
    curves = read(REFERENCE / "frozen_curves.json")
    for row in rows:
        key = row["key"]
        folder = root / "inputs" / key
        folder.mkdir(parents=True)
        for name in ("input.json", "reference_cpu_complete.json", "weights.json"):
            p = REFERENCE / "inputs" / key / name
            protect(p)
            shutil.copy2(p, folder / name)
        receipt = read(REFERENCE / "cases" / key / "complete.json")
        for name, sha in receipt["files"].items():
            p = REFERENCE / "cases" / key / name
            if file_digest(p) != sha:
                raise ValueError("Completed old control changed")
            protect(p)
        protect(REFERENCE / "cases" / key / "complete.json")
        write_json(folder / "partition_plan.json", initial_plan(row))
        write_json(folder / "reference_curves.json", curves[key])
    spec = {k: old[k] for k in SETTINGS} | {
        "version": VERSION,
        "cases": rows,
        "total_cases": 40,
        "reused_cases": 0,
        "execution_authorized": True,
        "authorization": "User: 取消按L1分数筛选候选，先对全视频划分事件，再做事件排序，继承排序上下文进行首次评分；同样QV20和Mr.HiSum20，旧对照直接复用",
        "selection_policy": "all_timeline_no_old_local_scores",
        "budget_owner": "Independent full-timeline event-first pilot; no old allowance transferred",
        "max_attempts": 36772,
        "max_attempts_per_shard": [sum(r["max_attempts"] for r in rows if r["shard"] == i) for i in range(4)],
        "max_logical_input_tokens": 903708672,
        "max_worker_starts": 4,
        "max_concurrent_gpus": 4,
        "max_worker_seconds": 3600,
        "max_gpu_seconds": 14400,
        "max_queue_seconds": 1800,
        "max_stall_seconds": 300,
        "min_free_disk_bytes": 30 * 1024**3,
        "retries": 0,
        "score_calls": 11545,
        "partition_calls": 2269,
        "max_comparison_calls": 22958,
        "generated_tokens": 0,
        "new_weight_calls": 0,
        "new_TG_calls": 0,
        "reference_root": str(REFERENCE),
        "primary_baseline": "QA5_context_weighted",
        "failure_policy": "Zero retries; independent score completion; failed/unattempted new conditions receive zero credit with full20 denominator.",
        "sampling": "Exact original RGB/PTS and preprocessed pixel tensor; scope duration defines original 3s score grid.",
        "no_old_local_prediction_read_by_worker": True,
        "cross_path_equivalence_claimed": False,
    }
    check_plan(spec)
    write_json(root / "scope.json", spec)
    shutil.copy2(PROTOCOL, root / "PROTOCOL.md")
    for name in ("model_manifest.json", "evaluation_binding.json", "metric_sources.json"):
        protect(REFERENCE / name)
        shutil.copy2(REFERENCE / name, root / name)
    write_json(root / "prior_predictions.json", {"files": prior, "completed_predictions_rerun": 0})
    verify_prior(root)
    print(
        json.dumps(
            {
                "cases": 40,
                "full_windows": 2309,
                "new_first_scores": 11545,
                "max_attempts": 36772,
                "shard_caps": spec["max_attempts_per_shard"],
            }
        ),
        flush=True,
    )


def question_contract(processor, record, question, spec, expected_prefix=None):
    batch = make_batch(processor, record, question, spec["context"])
    tokens = int(batch["input_ids"].numel())
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ("<|vision_end|>", "<|video_pad|>")]
    prefix = visual_prefix(batch["input_ids"][0].tolist(), *markers)
    if (
        tokens > spec["context"]
        or batch["decision_tasks"].tolist() != [1]
        or int(batch["score_mask"].sum()) != len(question["options"])
        or expected_prefix is not None
        and prefix != expected_prefix
    ):
        raise ValueError("Native context, option mask, or unchanged visual prefix contract failed")
    return {
        "qid": question["id"],
        "question_sha256": digest(question),
        "input_ids_sha256": tensor_digest(batch["input_ids"]),
        "input_tokens": tokens,
    }, prefix


def contracts(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only contracts required")
    from .contracts import Interval
    from .event_rank import comparison_question
    from .prompts import score_question

    spec = read(root / "scope.json")
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    maximum, total, rows = 0, 0, []
    for row in spec["cases"]:
        folder = root / "inputs" / row["key"]
        record, plan = read(folder / "input.json"), read(folder / "partition_plan.json")
        first = plan["windows"][0]
        original = score_question(
            Interval(first["id"], first["start"], first["end"]), "outcome", query=row["query_condition"]
        )
        _, prefix = question_contract(processor, record, original, spec)
        fixed = {}
        for entry in plan["questions"]:
            q = entry["question"]
            contract, _ = question_contract(processor, record, q, spec, prefix)
            fixed[q["id"]] = contract
            maximum = max(maximum, contract["input_tokens"])
            total += contract["input_tokens"]
        write_json(folder / "partition_contracts.json", fixed)
        # Long-target template smoke check; every adaptive actual query is fully checked again before forward.
        last = plan["windows"][-1]
        query = comparison_question(row, first, last, "budget_witness", "ab")
        c, _ = question_contract(processor, record, query, spec, prefix)
        maximum = max(maximum, c["input_tokens"])
        rows.append(
            {
                "key": row["key"],
                "prefix_digest": digest(prefix),
                "partition_questions": len(fixed),
                "comparison_template_tokens": c["input_tokens"],
            }
        )
    write_json(
        root / "cpu_contracts.json",
        {
            "status": "passed",
            "fixed_partition_questions": 2269,
            "partition_exact_logical_tokens": total,
            "max_prechecked_input_tokens": maximum,
            "cases": rows,
            "adaptive_questions": "frozen renderer and budget; actual question/token-ID hashes fsynced in runtime contracts, full question fsynced in request ledger before forward",
            "new_model_calls": 0,
            "gpu_allocations": 0,
        },
    )
    print(
        json.dumps({"CPU_contracts": "passed", "partition_tokens": total, "max_tokens": maximum}), flush=True
    )


def preflight(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only pixel preparation required")
    from .full_event_pixels import prepare_pixels

    with concurrent.futures.ProcessPoolExecutor(
        max_workers=2, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        futures = [
            pool.submit(prepare_pixels, str(root), r["key"]) for r in read(root / "scope.json")["cases"]
        ]
        receipts = []
        for future in concurrent.futures.as_completed(futures):
            receipt = future.result()
            receipts.append(receipt)
            print(
                json.dumps({"pixels_verified": receipt["key"], "completed": len(receipts), "total": 40}),
                flush=True,
            )
    write_json(root / "preflight.json", {"passed": True, "cases": receipts, "new_model_calls": 0})


def freeze(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or not read(root / "preflight.json")["passed"]:
        raise RuntimeError("CPU preflight required")
    review = read(root / "cpu_review.json")
    for name in ("cpu_contracts.json", "metric_preflight.json", "score_context_preflight.json"):
        if read(root / name).get("status") != "passed":
            raise ValueError("Required CPU preflight did not pass: " + name)
    if len(read(root / "preflight.json")["cases"]) != 40:
        raise ValueError("Every original pixel input must pass preflight")
    check_plan(read(root / "scope.json"))
    if not review["passed"] or any(file_digest(p) != sha for p, sha in review["checked_sources"].items()):
        raise ValueError("Reviewed source changed")
    verify_prior(root)
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, target / p.name)
    names = [
        "scope.json",
        "cpu_contracts.json",
        "preflight.json",
        "cpu_review.json",
        "prior_predictions.json",
        "model_manifest.json",
        "evaluation_binding.json",
        "metric_sources.json",
        "metric_preflight.json",
        "PROTOCOL.md",
        "cpu_tests.log",
        "cpu_lint.log",
        "score_context_preflight.json",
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
        for name, sha in read(root / "preparation.json")[group].items():
            if file_digest(root / name) != sha:
                raise ValueError("Frozen preparation changed: " + name)
    spec = read(root / "scope.json")
    check_plan(spec)
    add_vendor(spec["vendor"])
    return spec


def install_worker_read_guard(root):
    """Audit Python opens: old experiment outputs and evaluation labels are inaccessible to inference."""
    root, runs = root.resolve(), RUNS.resolve()
    binding = read(root / "evaluation_binding.json")
    labels = {Path(binding[k]).resolve() for k in ("qv_labels", "mr_labels")}

    def audit(event, args):
        if event != "open" or not isinstance(args[0], (str, bytes, os.PathLike)):
            return
        path = Path(os.fsdecode(args[0])).resolve()
        if path in labels or path.is_relative_to(runs) and not path.is_relative_to(root):
            raise RuntimeError("Inference attempted to open an old experiment or label: " + str(path))

    sys.addaudithook(audit)
    return {
        "guard": "Python open audit hook; source review also required",
        "old_runs_denied": str(runs),
        "current_run_allowed": str(root),
        "evaluation_label_paths_denied": [str(x) for x in sorted(labels)],
    }


def checked_cache(stats, expected):
    cache = dict(stats)
    if (
        cache["queries"] != expected
        or cache["misses"] != int(expected > 0)
        or cache["hits"] != max(0, expected - 1)
    ):
        raise ValueError("Official independent Cached stage contract differs")
    return cache


def worker(root, index):
    import numpy as np
    import torch

    from .full_l1 import release_new_pixels

    spec = verify(root)
    if (
        index not in range(4)
        or os.environ.get("CUDA_VISIBLE_DEVICES") != read(root / f"launch_{index}.json")["gpu_uuid"]
    ):
        raise RuntimeError("Bounded supervisor launch required")
    shard = root / f"shard_{index}"
    shard.mkdir(exist_ok=False)
    write_json(shard / "started.json", {"pid": os.getpid(), "time": time.time()})
    write_json(shard / "read_guard.json", install_worker_read_guard(root))
    atomic(shard / "progress.json", {"phase": "loading", "completed": 0, "attempts": 0, "time": time.time()})
    cap = spec["max_attempts_per_shard"][index]
    ledger = Ledger(
        shard / "requests.jsonl",
        None,
        spec
        | {
            "max_attempts": cap,
            "max_logical_input_tokens": cap * spec["context"],
            "max_worker_seconds": spec["max_worker_seconds"] - 60,
        },
    )
    backend, completed, current, used = None, [], None, set()
    try:
        processor = load_processor(spec["model"])
        for row in [r for r in spec["cases"] if r["shard"] == index]:
            current = row["key"]
            inputs, output = root / "inputs" / current, root / "cases" / current
            output.mkdir(parents=True, exist_ok=False)
            record, plan, weights = (
                read(inputs / n) for n in ("input.json", "partition_plan.json", "weights.json")
            )
            atomic(
                shard / "progress.json",
                {
                    "phase": "encoding",
                    "case": current,
                    "completed": len(completed),
                    "attempts": ledger.attempts,
                    "time": time.time(),
                },
            )
            if (
                file_digest(inputs / "pixels.npy")
                != read(inputs / "cpu_complete.json")["files"]["pixels.npy"]
            ):
                raise ValueError("Original processed pixels changed")
            pixels = torch.from_numpy(np.load(inputs / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Original pixel tensor changed")
            if backend is None:
                backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                write_json(shard / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            ledger.backend = backend
            before, caches, contracts_file = ledger.attempts, {}, output / "runtime_contracts.jsonl"
            contracts_file.touch(exist_ok=False)
            phase_counts = {"partition": 0, "ranking": 0, "first_score": 0}
            fixed_partition = read(inputs / "partition_contracts.json")

            def ask(
                q,
                phase,
                *,
                row=row,
                before=before,
                phase_counts=phase_counts,
                fixed_partition=fixed_partition,
                contracts_file=contracts_file,
                current=current,
                backend=backend,
            ):
                qid = q["id"]
                if qid in used or ledger.attempts - before >= row["max_attempts"]:
                    raise ValueError("Duplicate question or per-case bound exceeded")
                caps = {
                    "partition": row["partition_calls"],
                    "ranking": row["max_comparison_calls"],
                    "first_score": row["score_calls"],
                }
                if phase_counts[phase] >= caps[phase]:
                    raise ValueError("Stage call bound exceeded")
                batch, audit = backend.cpu_batch(q)
                contract = {
                    "qid": qid,
                    "question_sha256": digest(q),
                    "input_ids_sha256": tensor_digest(batch["input_ids"]),
                    "input_tokens": audit["input_tokens"],
                    "phase": phase,
                }
                if audit["input_tokens"] > spec["context"] or int(batch["score_mask"].sum()) != len(
                    q["options"]
                ):
                    raise ValueError("Actual adaptive query exceeds native contract")
                if (
                    phase == "partition"
                    and {k: contract[k] for k in fixed_partition[qid]} != fixed_partition[qid]
                ):
                    raise ValueError("Frozen partition input changed")
                with contracts_file.open("a") as stream:
                    stream.write(json.dumps(contract, ensure_ascii=False) + "\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                used.add(qid)
                phase_counts[phase] += 1
                answer = ledger(q, phase=phase)
                atomic(
                    shard / "progress.json",
                    {
                        "phase": phase,
                        "case": current,
                        "completed": len(completed),
                        "attempts": ledger.attempts,
                        "time": time.time(),
                    },
                )
                return answer

            with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                partition_answers = {
                    e["question"]["id"]: ask(e["question"], "partition") for e in plan["questions"]
                }
                caches["partition"] = dict(stats)
            caches["partition"] = checked_cache(caches["partition"], phase_counts["partition"])
            partition = assemble_partition(plan, partition_answers)
            write_json(output / "partition_responses.json", partition_answers)
            atomic(output / "partition.json", partition)
            with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                ranking = rank_events(row, partition["events"], lambda q, ask=ask: ask(q, "ranking"))
                caches["ranking"] = dict(stats)
            caches["ranking"] = checked_cache(caches["ranking"], phase_counts["ranking"])
            atomic(output / "ranking.json", ranking)
            score_plan = build_score_plan(row, partition, ranking)
            atomic(output / "score_plan.json", score_plan)
            responses = {}
            with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                for entry in score_plan["entries"]:
                    q = entry["question"]
                    responses[q["id"]] = ask(q, "first_score")
                caches["first_score"] = dict(stats)
            caches["first_score"] = checked_cache(caches["first_score"], phase_counts["first_score"])
            for phase, cache in caches.items():
                n = phase_counts[phase]
                if cache["queries"] != n or cache["misses"] != int(n > 0) or cache["hits"] != max(0, n - 1):
                    raise ValueError("Official independent Cached count differs")
            if (
                phase_counts["partition"] != row["partition_calls"]
                or phase_counts["first_score"] != row["score_calls"]
            ):
                raise ValueError("Missing full-timeline partition or score questions")
            prediction = export_scores(score_plan, responses, weights, row["duration"], row["grid_seconds"])
            write_json(output / "responses.json", responses)
            write_json(output / "prediction.json", prediction)
            write_json(
                output / "cache_receipt.json",
                {
                    "stages": caches,
                    "prefix_sha256": backend.prefix_sha256,
                    "feature_id": backend.feature_id,
                    "phase_counts": phase_counts,
                    "all_windows_first_scored": True,
                    "old_local_predictions_read": False,
                    "cross_path_equivalence_claimed": False,
                },
            )
            names = (
                "score_plan.json",
                "responses.json",
                "prediction.json",
                "cache_receipt.json",
                "runtime_contracts.jsonl",
            )
            atomic(
                output / "score_complete.json",
                {
                    "status": "complete",
                    "key": current,
                    "attempts": len(responses),
                    "files": {n: file_digest(output / n) for n in names},
                },
            )
            extra = ("score_complete.json", "partition_responses.json", "partition.json", "ranking.json")
            atomic(
                output / "complete.json",
                {
                    "status": "complete",
                    "key": current,
                    "attempts": ledger.attempts - before,
                    "files": {n: file_digest(output / n) for n in names + extra},
                },
            )
            release_new_pixels(root, current)
            completed.append(current)
        atomic(
            shard / "complete.json",
            {
                "status": "complete",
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
            shard / "progress.json",
            {
                "phase": "complete",
                "completed": len(completed),
                "attempts": ledger.attempts,
                "time": time.time(),
            },
        )
    except BaseException as exc:
        atomic(
            shard / "failure.json",
            {
                "case": current,
                "error": repr(exc),
                "traceback": traceback.format_exc(),
                "completed": completed,
                "attempts": ledger.attempts,
                "successes": ledger.successes,
                "logical_input_tokens": ledger.tokens,
                "retry": False,
            },
        )
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("prepare", "contracts", "preflight", "freeze", "queue", "worker", "evaluate")
    )
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--shard", type=int)
    args = parser.parse_args()
    if args.action == "queue":
        from .tg_full import queue

        queue(args.root, verify_fn=verify, module="highlightjev.full_event_experiment")
    elif args.action == "worker":
        worker(args.root, args.shard)
    elif args.action == "evaluate":
        from .full_event_analysis import evaluate

        evaluate(args.root)
    else:
        globals()[args.action](args.root)


if __name__ == "__main__":
    main()
