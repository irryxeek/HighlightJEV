"""Bounded QV20/Mr.HiSum20 relative-event QA over immutable completed L1/L2."""

import argparse
import concurrent.futures
import json
import multiprocessing
import os
import shutil
import time
import traceback
from collections import Counter
from pathlib import Path

from .campaign import atomic, read
from .contracts import digest, file_digest, write_json
from .event_rank import VERSION, apply_comparisons, candidate_plan, export_order
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .qa_weighted_full import window_scores
from .run import Ledger
from .tg_full import verify_prior
from .tg_m2m4_pilot import visual_prefix

PROJECT = Path("/home/linyifei/MERIT")
RUNS = Path("/ssd/linyifei/highlightjev/runs")
WEIGHTS = RUNS / "qa_context_full_qv1550_mr1888_20261117_v1"
EVENTS = {"qv": RUNS / "l2_qa_qv20_20261114_v1", "mrhisum": RUNS / "l2_qa_mrhisum20_20261114_v1"}
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_event_rank_qv20_mr20_2026-11-17/v1"
PROTOCOL = PROJECT / "docs/highlightjev_event_rank_qv20_mr20_protocol_2026-11-17.md"
PRIMARY = "QA_event_relative"
BASELINE = "QA5_context_weighted"


def check_plan(spec):
    expected = [(r["key"], ds) for ds, root in EVENTS.items() for r in read(root / "scope.json")["cases"]]
    actual = [(r["key"], r["dataset"]) for r in spec["cases"]]
    limits = {
        "version": VERSION,
        "execution_authorized": True,
        "max_attempts": 670,
        "max_attempts_per_shard": [268, 402],
        "max_logical_input_tokens": 16465920,
        "max_worker_starts": 2,
        "max_concurrent_gpus": 2,
        "max_worker_seconds": 1800,
        "max_gpu_seconds": 3600,
        "retries": 0,
        "diagnostic_new_questions": 0,
        "new_L1_calls": 0,
        "new_merge_calls": 0,
        "new_weight_calls": 0,
    }
    if actual != expected or any(spec[k] != v for k, v in limits.items()):
        raise ValueError("Frozen forty-case scope or independent limits changed")
    if Counter(r["shard"] for r in spec["cases"]) != {0: 20, 1: 20}:
        raise ValueError("One fixed dataset per worker is required")


def prepare_pixels(root, key):
    """New comparison inputs only; original RGB, PTS, preprocessing and bytes must match."""
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only pixel preparation")
    import numpy as np
    import torch
    from transformers.video_utils import VideoMetadata

    from .tg_full import cpu_processor

    root = Path(root)
    spec = read(root / "scope.json")
    if spec["version"] != VERSION or spec["new_L1_calls"] or spec["new_merge_calls"]:
        raise ValueError("Only new relative comparisons are authorized")
    row = next(r for r in spec["cases"] if r["key"] == key)
    folder = root / "inputs" / key
    if (folder / "cpu_complete.json").exists():
        raise ValueError("Do not overwrite a completed CPU input")
    add_vendor(spec["vendor"])
    from timejev.vision import resolution_for_budget
    from videojev_hf.videojev_temporal import pair_timeline
    from videojev_hf.videojev_video import read_video

    torch.set_num_threads(2)
    began = time.monotonic()
    record, reference = read(folder / "input.json"), read(folder / "reference_cpu_complete.json")
    if (
        file_digest(folder / "input.json") != reference["files"]["input.json"]
        or file_digest(row["video_path"]) != row["media_sha256"]
    ):
        raise ValueError("Original input or video changed")
    processor = cpu_processor(spec["model"])
    sample = read_video(
        {"video_path": row["video_path"], "duration": row["duration"]},
        spec["fps"],
        max_frames=spec["max_frames"],
    )
    if (
        sample["sampled_duration"] != record["sampled_duration"]
        or sample["times"].tolist() != record["requested_times"]
        or sample["decoded_times"].tolist() != record["decoded_pts"]
        or tensor_digest(torch.from_numpy(sample["video"])) != record["raw_rgb_sha256"]
    ):
        raise ValueError("Original sampled RGB or true PTS did not reproduce")
    n, h, w, _ = sample["video"].shape
    resolution = resolution_for_budget(processor, n, h, w, spec["visual_tokens"])
    if resolution != record["resolution"]:
        raise ValueError("Resolution changed")
    native = processor.video_processor(
        videos=[sample["video"]],
        video_metadata=[VideoMetadata(total_num_frames=n, fps=sample["fps"], frames_indices=list(range(n)))],
        do_sample_frames=False,
        size={
            "shortest_edge": processor.video_processor.size["shortest_edge"],
            "longest_edge": n * resolution["max_frame_pixels"],
        },
        return_tensors="pt",
    )
    pixels = native["pixel_values_videos"]
    times, bounds = pair_timeline(sample["times"], sample["sampled_duration"])
    if (
        native["video_grid_thw"][0].tolist() != record["grid_thw"]
        or times.tolist() != record["score_times"]
        or bounds.tolist() != record["score_bounds"]
        or tensor_digest(pixels) != record["pixels_sha256"]
    ):
        raise ValueError("Processed pixels or time grid changed")
    np.save(folder / "pixels.npy", pixels.numpy(), allow_pickle=False)
    if file_digest(folder / "pixels.npy") != reference["files"]["pixels.npy"] or torch.cuda.is_initialized():
        raise ValueError("Pixel file differs or CUDA was initialized during CPU preparation")
    receipt = {
        "key": key,
        "files": {name: file_digest(folder / name) for name in ("input.json", "pixels.npy")},
        "cpu_seconds": time.monotonic() - began,
        "original_RGB_PTS_pixels_identical": True,
        "new_model_calls": 0,
        "gpu_allocations": 0,
    }
    write_json(folder / "cpu_complete.json", receipt)
    return receipt


def prepare(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU preparation only")
    root.mkdir(parents=True, exist_ok=False)
    old = read(WEIGHTS / "scope.json")
    old_rows = {r["key"]: r for r in old["cases"]}
    old_curves = read(WEIGHTS / "frozen_curves.json")
    rows, plans, prior = [], {}, {}

    def protect(path):
        prior[str(path)] = file_digest(path)

    for source in (WEIGHTS, *EVENTS.values()):
        done = read(source / "complete.json")
        if done["status"] != "complete" or file_digest(source / "results.json") != done["results_sha256"]:
            raise ValueError("Prior experiment is not frozen and complete")
        for name in ("scope.json", "results.json", "complete.json", "all_workers_exited.json"):
            protect(source / name)
        for path in source.glob("shard_*/requests.jsonl"):
            protect(path)
    protect(WEIGHTS / "frozen_curves.json")
    for shard, (ds, source) in enumerate(EVENTS.items()):
        previous = read(source / "scope.json")
        for name in (
            "model_revision",
            "model_manifest_sha256",
            "upstream_commit",
            "fps",
            "max_frames",
            "visual_tokens",
            "context",
        ):
            if previous[name] != old[name]:
                raise ValueError("Model/input mismatch between existing references")
        for original in previous["cases"]:
            if original["dataset"] != ds:
                raise ValueError("Existing event scope contains the wrong dataset")
            key = original["key"]
            base = old_rows[key]
            for name in (
                "video_path",
                "duration",
                "annotation_duration",
                "media_sha256",
                "qa_source",
                "qa_input_source",
                "query_condition",
            ):
                if original[name] != base[name]:
                    raise ValueError("Frozen case identity differs: " + key + ":" + name)
            if base["duration"] != base["annotation_duration"]:
                raise ValueError("This fixed forty-case pilot has no repaired partial tails")
            row = base | {
                "shard": shard,
                "event_source": str(source / "cases" / key),
                "event_input_source": str(source / "inputs" / key),
                "original_shard": base["shard"],
            }
            l1_path, event_path = Path(row["qa_source"]) / "l1.json", source / "cases" / key / "l2.json"
            weight_path = WEIGHTS / "cases" / key / "weights.json"
            l1, events, weights = read(l1_path), read(event_path), read(weight_path)
            for folder in (Path(row["qa_source"]), source / "cases" / key, WEIGHTS / "cases" / key):
                done = read(folder / "complete.json")
                if done["status"] != "complete":
                    raise ValueError("An old case is incomplete")
                for name, sha in done["files"].items():
                    if file_digest(folder / name) != sha:
                        raise ValueError("Original prediction or receipt changed")
                    protect(folder / name)
                protect(folder / "complete.json")
            for p in (l1_path, event_path, weight_path):
                protect(p)
            scores = {w["interval"]["id"]: window_scores(w, weights)[BASELINE] for w in l1}
            plan = candidate_plan(row, l1, events, scores)
            identity = export_order(plan, plan["baseline_order"], l1, row["duration"], row["grid_seconds"])
            if [c["score"] for c in identity["dense"]] != old_curves[key][BASELINE]:
                raise ValueError("Identity ordering must reproduce the original weighted curve exactly")
            anchors = [e["anchor"] for e in plan["candidates"] if e["anchor"] is not None]
            envelope = []
            for e in plan["candidates"]:
                if e["anchor"] is not None:
                    values = [scores[i] for i in e["parent_ids"] if scores[i] is not None]
                    envelope.append(
                        [min(values) - e["anchor"] + min(anchors), max(values) - e["anchor"] + max(anchors)]
                    )
            if min(a for a, _ in envelope) <= -1:
                raise ValueError(
                    "Some event permutation could promote unknown above known; stop before inference"
                )
            plan["all_permutation_score_envelope"] = [
                min(a for a, _ in envelope),
                max(b for _, b in envelope),
            ]
            plans[key] = plan
            row["formal_questions"] = plan["formal_questions"]
            rows.append(row)
            folder = root / "inputs" / key
            folder.mkdir(parents=True)
            for name in ("input.json", "reference_cpu_complete.json"):
                original_file = source / "inputs" / key / name
                protect(original_file)
                shutil.copy2(original_file, folder / name)
            write_json(folder / "event_plan.json", plan)
            write_json(folder / "reference_curves.json", old_curves[key])
    fields = (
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
    spec = {k: old[k] for k in fields} | {
        "version": VERSION,
        "cases": rows,
        "total_cases": 40,
        "reused_cases": 0,
        "execution_authorized": True,
        "authorization": "User: 在QV20和Mr.HiSum20测试事件级相对排序，固定候选事件、输入帧、事件内旧分数和选片器，已完成结果不要重跑",
        "budget_owner": "Independent event-relative pilot; no prior allowance transferred",
        "max_attempts": 670,
        "max_attempts_per_shard": [268, 402],
        "max_logical_input_tokens": 16465920,
        "max_worker_starts": 2,
        "max_concurrent_gpus": 2,
        "max_worker_seconds": 1800,
        "max_gpu_seconds": 3600,
        "max_queue_seconds": 1800,
        "max_stall_seconds": 300,
        "min_free_disk_bytes": 30 * 1024**3,
        "retries": 0,
        "diagnostic_new_questions": 0,
        "new_L1_calls": 0,
        "new_merge_calls": 0,
        "new_weight_calls": 0,
        "generated_tokens": 0,
        "primary_baseline": BASELINE,
        "frozen_weight_root": str(WEIGHTS),
        "frozen_event_roots": {k: str(v) for k, v in EVENTS.items()},
        "export": "Permute existing known-duration event mean anchors by relative order; add one offset per event to old known window scores. Unknown and outside-candidate values unchanged; no clipping.",
        "abstention": "Only reversed-position consistent winners add edges. SCC cycles keep original order internally. Stable topological ordering; no preferences is exact identity.",
        "all_unknown_candidate": "Retain old candidate and -1 exported values, lock out of numeric reordering, no new scores.",
        "failure_policy": "Zero retries, stop on technical error; failed or unattempted new conditions get zero metric credit, full40 retained.",
        "cache_policy": "Official independent five-option QA Cached branches; no fresh-path repeats or historical questions rerun.",
        "cross_path_equivalence_claimed": False,
    }
    check_plan(spec)
    if [sum(r["formal_questions"] for r in rows if r["shard"] == i) for i in range(2)] != [268, 402]:
        raise ValueError("Frozen comparison count changed")
    write_json(root / "scope.json", spec)
    shutil.copy2(PROTOCOL, root / "PROTOCOL.md")
    for name in ("model_manifest.json", "evaluation_binding.json", "metric_sources.json"):
        protect(WEIGHTS / name)
        shutil.copy2(WEIGHTS / name, root / name)
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ("<|vision_end|>", "<|video_pad|>")]
    totals, maximum = [0, 0], 0
    for row in rows:
        folder, plan = root / "inputs" / row["key"], plans[row["key"]]
        record = read(folder / "input.json")
        old_question_path = Path(row["qa_input_source"]) / "questions.json"
        protect(old_question_path)
        old_question = read(old_question_path)[0]["question"]
        original_batch = make_batch(processor, record, old_question, spec["context"])
        prefix = visual_prefix(original_batch["input_ids"][0].tolist(), *markers)
        contracts = {}
        for q in plan["questions"]:
            batch = make_batch(processor, record, q, spec["context"])
            tokens = int(batch["input_ids"].numel())
            if (
                batch["decision_tasks"].tolist() != [1]
                or int(batch["score_mask"].sum()) != 5
                or visual_prefix(batch["input_ids"][0].tolist(), *markers) != prefix
                or tokens > spec["context"]
            ):
                raise ValueError("QA option mask, unchanged visual prefix or context contract failed")
            contracts[q["id"]] = {
                "question_sha256": digest(q),
                "input_ids_sha256": tensor_digest(batch["input_ids"]),
                "input_tokens": tokens,
                "options": 5,
            }
            totals[row["shard"]] += tokens
            maximum = max(maximum, tokens)
        write_json(folder / "contracts.json", contracts)
    if sum(totals) > spec["max_logical_input_tokens"]:
        raise ValueError("Exact input token count exceeds independent cap")
    write_json(
        root / "cpu_contracts.json",
        {
            "formal_questions": 670,
            "exact_tokens_per_shard": totals,
            "exact_total_logical_tokens": sum(totals),
            "max_input_tokens": maximum,
            "original_visual_prefix_identical": True,
            "identity_export_exact": True,
            "candidates": 178,
            "rankable": 177,
            "locked_all_unknown": 1,
            "new_model_calls": 0,
        },
    )
    write_json(root / "prior_predictions.json", {"files": prior, "completed_predictions_rerun": 0})
    verify_prior(root)
    print(
        json.dumps(
            {
                "CPU_contracts_complete": True,
                "formal_questions": 670,
                "exact_logical_tokens": sum(totals),
                "max_input_tokens": maximum,
            }
        ),
        flush=True,
    )


def preflight(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preflight")
    spec = read(root / "scope.json")
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=2, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        futures = [pool.submit(prepare_pixels, str(root), r["key"]) for r in spec["cases"]]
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
        raise RuntimeError("Successful CPU preflight required")
    spec, review = read(root / "scope.json"), read(root / "cpu_review.json")
    check_plan(spec)
    if not review["passed"] or any(file_digest(p) != sha for p, sha in review["checked_sources"].items()):
        raise ValueError("Reviewed source changed")
    verify_prior(root)
    for name, sha in read(root / "model_manifest.json").items():
        if file_digest(Path(spec["model"]) / name) != sha:
            raise ValueError("Frozen checkpoint changed")
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, target / p.name)
    files = {
        str(p.relative_to(root)): file_digest(p)
        for p in root.rglob("*.json")
        if "source_snapshot" not in p.parts
    }
    for name in ("PROTOCOL.md", "cpu_tests.log", "cpu_lint.log"):
        files[name] = file_digest(root / name)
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


def worker(root, shard_index):
    import numpy as np
    import torch

    from .full_l1 import release_new_pixels

    spec = verify(root)
    if (
        shard_index not in (0, 1)
        or os.environ.get("CUDA_VISIBLE_DEVICES") != read(root / f"launch_{shard_index}.json")["gpu_uuid"]
    ):
        raise RuntimeError("Only the bounded supervisor can start a model worker")
    shard = root / f"shard_{shard_index}"
    shard.mkdir(exist_ok=False)
    write_json(shard / "started.json", {"pid": os.getpid(), "time": time.time()})
    atomic(shard / "progress.json", {"phase": "loading", "completed": 0, "attempts": 0, "time": time.time()})
    limit = spec["max_attempts_per_shard"][shard_index]
    ledger = Ledger(
        shard / "requests.jsonl",
        None,
        spec | {"max_attempts": limit, "max_logical_input_tokens": limit * spec["context"]},
    )
    backend, completed, current, used_ids = None, [], None, set()
    try:
        processor = load_processor(spec["model"])
        for row in [r for r in spec["cases"] if r["shard"] == shard_index]:
            current = row["key"]
            folder, output = root / "inputs" / current, root / "cases" / current
            output.mkdir(parents=True, exist_ok=False)
            plan, contracts, record = (
                read(folder / n) for n in ("event_plan.json", "contracts.json", "input.json")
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
                file_digest(folder / "pixels.npy")
                != read(folder / "cpu_complete.json")["files"]["pixels.npy"]
            ):
                raise ValueError("Frozen pixel file changed")
            pixels = torch.from_numpy(np.load(folder / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Frozen pixel tensor changed")
            if backend is None:
                backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                write_json(shard / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            ledger.backend = backend
            responses, before = {}, ledger.attempts
            with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                for question in plan["questions"]:
                    qid, contract = question["id"], contracts[question["id"]]
                    if qid in used_ids:
                        raise ValueError("Repeated experiment question is forbidden")
                    batch, audit = backend.cpu_batch(question)
                    if (
                        digest(question) != contract["question_sha256"]
                        or tensor_digest(batch["input_ids"]) != contract["input_ids_sha256"]
                        or audit["input_tokens"] != contract["input_tokens"]
                    ):
                        raise ValueError("Runtime question differs from CPU contract")
                    used_ids.add(qid)
                    responses[qid] = ledger(question, phase="event_relative")
                    atomic(
                        shard / "progress.json",
                        {
                            "phase": "comparing",
                            "case": current,
                            "completed": len(completed),
                            "attempts": ledger.attempts,
                            "time": time.time(),
                        },
                    )
                cache = dict(stats)
            if (
                cache["misses"] != 1
                or cache["hits"] != len(responses) - 1
                or cache["queries"] != len(responses)
            ):
                raise ValueError("Official independent Cached accounting differs")
            if ledger.attempts - before != plan["formal_questions"]:
                raise ValueError("Unexpected question count")
            l1 = read(Path(row["qa_source"]) / "l1.json")
            result = apply_comparisons(plan, responses, l1, row["duration"], row["grid_seconds"])
            write_json(output / "responses.json", responses)
            write_json(output / "ranking.json", result)
            write_json(
                output / "cache_receipt.json",
                {
                    "cache": cache,
                    "prefix_sha256": backend.prefix_sha256,
                    "feature_id": backend.feature_id,
                    "new_L1_calls": 0,
                    "new_merge_calls": 0,
                    "cross_path_equivalence_claimed": False,
                },
            )
            write_json(
                output / "complete.json",
                {
                    "status": "complete",
                    "key": current,
                    "attempts": len(responses),
                    "files": {
                        n: file_digest(output / n)
                        for n in ("responses.json", "ranking.json", "cache_receipt.json")
                    },
                },
            )
            release_new_pixels(root, current)
            completed.append(current)
            ledger.answers.clear()
        write_json(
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
        write_json(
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
    parser.add_argument("action", choices=("prepare", "preflight", "freeze", "queue", "worker", "evaluate"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--shard", type=int)
    args = parser.parse_args()
    if args.action == "queue":
        from .tg_full import queue

        queue(args.root, verify_fn=verify, module="highlightjev.event_rank_experiment")
    elif args.action == "worker":
        worker(args.root, args.shard)
    elif args.action == "evaluate":
        from .event_rank_analysis import evaluate

        evaluate(args.root)
    else:
        globals()[args.action](args.root)


if __name__ == "__main__":
    main()
