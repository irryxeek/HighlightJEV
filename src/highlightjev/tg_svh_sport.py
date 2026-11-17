"""Sport-conditioned SVH35 rerun; all controls and exact input hashes reused."""

import argparse
import concurrent.futures
import importlib.util
import json
import multiprocessing
import os
import shutil
import time
import traceback
from collections import Counter
from pathlib import Path

from .campaign import atomic, read
from .contracts import DIMENSIONS, file_digest, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive
from .tg_full import verify_prior
from .tg_fusion_analysis import mean_fusion
from .tg_m2m4_pilot import visual_prefix
from .tg_pilot import TGBackend, independent_probabilities
from .tg_svhighlights import SPORT_CONDITIONED_PROMPT_VERSION, official_metrics, project_svh
from .tg_svhighlights import sport_conditioned_questions as all_questions
from .tg_value_pilot import fuse_max

VERSION = SPORT_CONDITIONED_PROMPT_VERSION
PROJECT = Path("/home/linyifei/MERIT")
PREPARED = PROJECT / "docs/artifacts/highlightjev_svh_sport_condition_2026-11-15"
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_svh_sport35_2026-11-15"
REPORT = PROJECT / "docs/highlightjev_svh_sport35_results_2026-11-15.md"
ARMS = ("TG_single", "TG5_M2M4_max", "TG5_M2M4_mean", "TG5_sport_max", "TG5_sport_mean")
METRICS = ("HL-mAP", "HL-Hit1", "HL-Hitk", "HL-IoU")


def questions(row):
    """Only new value prompts enter a model worker; the single-query control is reused."""
    return all_questions(row)[1:]


def expected_tokens(contracts):
    # Five fresh, one cache warm-up with NEW outcome prompt, five formal, five repeat.
    return 3 * sum(c["input_tokens"] for c in contracts) + contracts[0]["input_tokens"]


def check_plan(spec):
    rows = spec["cases"]
    if (
        spec["version"] != VERSION
        or len(rows) != 35
        or len({r["key"] for r in rows}) != 35
        or not spec["execution_authorized"]
        or spec["retries"] != 0
        or spec["max_attempts"] != 560
        or spec["formal_new_questions"] != 175
        or spec["max_attempts_per_shard"] != [16 * sum(r["shard"] == i for r in rows) for i in range(4)]
        or spec["max_worker_starts"] != 4
        or spec["max_concurrent_gpus"] != 4
        or spec["max_worker_seconds"] != 1800
        or spec["max_gpu_seconds"] != 7200
        or spec["max_logical_input_tokens"] != 560 * 24576
    ):
        raise ValueError("Sport-conditioned fixed35 authorization or limits changed")
    old = read(Path(spec["reference_root"]) / "scope.json")
    if rows != old["cases"]:
        raise ValueError("Fixed identities or original sampling metadata changed")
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
            raise ValueError("Original model/input condition changed: " + field)


def prepare(root, reference):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Preparation is CPU-only")
    old, done = read(reference / "scope.json"), read(reference / "complete.json")
    if (
        done["status"] != "complete"
        or done["completed"] != 35
        or file_digest(reference / "results.json") != done["results_sha256"]
    ):
        raise ValueError("Require complete unchanged SVH35 controls")
    prepared = read(PREPARED / "receipt.json")
    for name, sha in prepared["artifacts"].items():
        if file_digest(PREPARED / name) != sha:
            raise ValueError("Prepared prompt artifact changed")
    prompt_rows = read(PREPARED / "questions.json")["cases"]
    if [r["key"] for r in prompt_rows] != [r["key"] for r in old["cases"]]:
        raise ValueError("Prepared prompt scope changed")
    root.mkdir(parents=True, exist_ok=False)
    protected = dict(read(reference / "prediction_freeze.json")["files"])
    protected.update(read(reference / "results.json")["cost"]["ledger_sha256"])
    for name in (
        "scope.json",
        "complete.json",
        "results.json",
        "selection.json",
        "evaluation_binding.json",
        "svhighlights_eval.py",
        "model_manifest.json",
    ):
        protected[str(reference / name)] = file_digest(reference / name)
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
        run_root=str(root),
        total_cases=35,
        reused_cases=0,
        execution_authorized=True,
        authorization="User: 加入运动类别后的五维TG，同样35场，采样和其他设置不变；对比max、平均、单query，旧对照复用",
        budget_owner="Independent sport-conditioned SVH35 run; no old allowance transfer",
        formal_new_questions=175,
        diagnostic_new_questions=385,
        max_attempts=560,
        max_attempts_per_shard=[16 * sum(r["shard"] == i for r in old["cases"]) for i in range(4)],
        max_logical_input_tokens=560 * 24576,
        generated_tokens=0,
        retries=0,
        max_worker_starts=4,
        max_concurrent_gpus=4,
        max_worker_seconds=1800,
        max_gpu_seconds=7200,
        max_queue_seconds=3600,
        max_stall_seconds=300,
        max_cpu_workers=4,
        max_cpu_prepare_seconds=7200,
        min_free_disk_bytes=30 * 1024**3,
        cache_repeat_tolerance=1e-5,
        cache_policy="One new-query warm-up, five formal hits, five repeated hits; fresh comparison separately",
        prompt_manifest_sha256=file_digest(PREPARED / "questions.json"),
        frozen_old_prompt_spec=old["prompt_spec"],
        reported_arms=list(ARMS),
        labels_previously_viewed=True,
        new_label_access_only_after_prediction_freeze=True,
        only_intervention="Five generic value-query prefixes replaced by original sport-highlight task scope",
        input_restoration="Seek exact saved PTS; require complete original RGB, processed tensor and file byte hashes",
        failure_policy="No retry/replacement; all35 denominator, zero metric credit for incomplete new cases",
        control_model_calls=0,
        no_QA_L2_L3_audio_or_rewatch=True,
    )
    check_plan(spec)
    write_json(root / "scope.json", spec)
    shutil.copy2(PREPARED / "questions.json", root / "prompt_manifest.json")
    for name in ("model_manifest.json", "evaluation_binding.json", "svhighlights_eval.py", "selection.json"):
        shutil.copy2(reference / name, root / name)
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ("<|vision_end|>", "<|video_pad|>")]
    receipts, deltas = [], []
    for row, promised in zip(spec["cases"], prompt_rows, strict=True):
        key, src = row["key"], reference / "inputs" / row["key"]
        dst = root / "inputs" / key
        dst.mkdir(parents=True)
        for name in ("input.json", "coverage.json", "cpu_complete.json", "tg_contracts.json"):
            protected[str(src / name)] = file_digest(src / name)
        for name, target in (
            ("input.json", "input.json"),
            ("coverage.json", "coverage.json"),
            ("cpu_complete.json", "reference_cpu_complete.json"),
        ):
            shutil.copy2(src / name, dst / target)
        record, original = read(dst / "input.json"), read(src / "tg_contracts.json")
        qs = questions(row)
        if all_questions(row) != promised["questions"] or all_questions(row)[0] != original[0]["question"]:
            raise ValueError("Revised prompt or reused single control changed")
        contracts = []
        for q, before in zip(qs, original[1:], strict=True):
            batch = make_batch(processor, record, q, spec["context"])
            prefix = visual_prefix(batch["input_ids"][0].tolist(), *markers)
            psha = tensor_digest(batch["input_ids"][0, : len(prefix)])
            msha = tensor_digest(batch["score_mask"])
            if (
                psha != before["visual_prefix_sha256"]
                or msha != before["score_mask_sha256"]
                or batch["decision_tasks"].tolist() != [0]
                or batch["score_mask"].sum().item() != record["grid_thw"][0]
            ):
                raise ValueError("The query prefix changed video inputs or TG positions")
            count = batch["input_ids"].numel()
            contracts.append(
                {
                    "question": q,
                    "input_tokens": count,
                    "input_ids_sha256": tensor_digest(batch["input_ids"]),
                    "score_mask_sha256": msha,
                    "visual_prefix_sha256": psha,
                    "old_input_tokens": before["input_tokens"],
                }
            )
            deltas.append(count - before["input_tokens"])
        write_json(dst / "tg_contracts.json", contracts)
        receipts.append(
            {
                "key": key,
                "shard": row["shard"],
                "logical_tokens": expected_tokens(contracts),
                "maximum_input_tokens": max(c["input_tokens"] for c in contracts),
            }
        )
    write_json(root / "prior_predictions.json", {"files": protected, "control_model_calls": 0})
    verify_prior(root)
    totals = [sum(r["logical_tokens"] for r in receipts if r["shard"] == i) for i in range(4)]
    if sum(totals) > spec["max_logical_input_tokens"]:
        raise ValueError("Absolute logical input-token limit exceeded")
    write_json(
        root / "cpu_contracts.json",
        {
            "cases": receipts,
            "prepared": 35,
            "exact_logical_tokens_per_shard": totals,
            "exact_total_logical_tokens": sum(totals),
            "extra_tokens_per_value_query_range": [min(deltas), max(deltas)],
            "max_input_tokens": max(r["maximum_input_tokens"] for r in receipts),
            "same_visual_prefix_and_TG_mask": True,
            "new_model_calls": 0,
            "gpu_allocations": 0,
        },
    )
    print(
        json.dumps(
            {
                "contracts": 35,
                "new_formal": 175,
                "attempts": 560,
                "logical_tokens": sum(totals),
                "extra_tokens": [min(deltas), max(deltas)],
            }
        ),
        flush=True,
    )


def restore_pixels(root, key):
    """Restore already chosen frames without changing sampling; stop on any byte mismatch."""
    import av
    import numpy as np
    import torch
    from transformers.video_utils import VideoMetadata

    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Pixel restoration must be CPU-only")
    root, start = Path(root), time.monotonic()
    spec = read(root / "scope.json")
    row = next(r for r in spec["cases"] if r["key"] == key)
    folder = root / "inputs" / key
    if (folder / "cpu_complete.json").exists():
        raise ValueError("Do not repeat completed pixel restoration")
    torch.set_num_threads(2)
    record, before = read(folder / "input.json"), read(folder / "reference_cpu_complete.json")
    if (
        file_digest(folder / "input.json") != before["files"]["input.json"]
        or file_digest(row["video_path"]) != row["media_sha256"]
    ):
        raise ValueError("Original input or media changed")
    frames, actual = [], []
    with av.open(row["video_path"]) as container:
        stream = container.streams.video[0]
        stream.thread_type, stream.thread_count = "AUTO", 2
        first = next(container.decode(stream))
        origin = float(first.pts * first.time_base)
        for target in record["decoded_pts"]:
            container.seek(
                int(max(0.0, target + origin - 1.0) / stream.time_base), stream=stream, backward=True
            )
            chosen = None
            for frame in container.decode(stream):
                if frame.pts is None:
                    raise ValueError("Missing PTS when restoring original frame")
                stamp = float(frame.pts * frame.time_base) - origin
                if abs(stamp - target) <= 1e-7:
                    chosen = frame
                    break
                if stamp > target + 1e-7:
                    raise ValueError("Seek did not reproduce original PTS")
            if chosen is None:
                raise ValueError("Original sampled frame unavailable")
            frames.append(torch.from_numpy(chosen.to_ndarray(format="rgb24")))
            actual.append(stamp)
    rgb = torch.stack(frames)
    del frames
    if actual != record["decoded_pts"] or tensor_digest(rgb) != record["raw_rgb_sha256"]:
        raise ValueError("Restored whole512 RGB bytes or PTS differ")
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    from timejev.vision import resolution_for_budget

    n, h, w, _ = rgb.shape
    resolution = resolution_for_budget(processor, n, h, w, spec["visual_tokens"])
    if resolution != record["resolution"]:
        raise ValueError("Original visual resolution changed")
    native = processor.video_processor(
        videos=[rgb.numpy()],
        video_metadata=[VideoMetadata(total_num_frames=n, fps=record["fps"], frames_indices=list(range(n)))],
        do_sample_frames=False,
        size={
            "shortest_edge": processor.video_processor.size["shortest_edge"],
            "longest_edge": n * resolution["max_frame_pixels"],
        },
        return_tensors="pt",
    )
    pixels = native["pixel_values_videos"]
    if (
        native["video_grid_thw"][0].tolist() != record["grid_thw"]
        or tensor_digest(pixels) != record["pixels_sha256"]
    ):
        raise ValueError("Processed pixels or temporal grid changed")
    np.save(folder / "pixels.npy", pixels.numpy(), allow_pickle=False)
    if file_digest(folder / "pixels.npy") != before["files"]["pixels.npy"] or torch.cuda.is_initialized():
        raise ValueError("Restored pixel file changed or CUDA initialized")
    receipt = {
        "key": key,
        "cpu_seconds": time.monotonic() - start,
        "new_model_calls": 0,
        "original_RGB_pixels_PTS_identical": True,
        "cuda_initialized": False,
        "files": {n: file_digest(folder / n) for n in ("input.json", "pixels.npy", "tg_contracts.json")},
    }
    write_json(folder / "cpu_complete.json", receipt)
    return receipt


def preprocess(root):
    spec = read(root / "scope.json")
    with (root / "preprocessing_started.json").open("x") as f:
        json.dump({"pid": os.getpid(), "time": time.time()}, f)
    receipts = []
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=4, mp_context=multiprocessing.get_context("spawn")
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
            print(json.dumps({"restored": len(receipts), **receipts[-1]}), flush=True)
    write_json(root / "pixel_restoration.json", {"prepared": 35, "cases": receipts, "gpu_allocations": 0})


def freeze(root):
    if (
        os.environ.get("CUDA_VISIBLE_DEVICES") != ""
        or read(root / "pixel_restoration.json")["prepared"] != 35
    ):
        raise RuntimeError("Complete CPU inputs before GPU freeze")
    check_plan(read(root / "scope.json"))
    verify_prior(root)
    review = read(root / "cpu_review.json")
    if not review["passed"]:
        raise ValueError("CPU review failed")
    for name, sha in review["checked_sources"].items():
        if file_digest(name) != sha:
            raise ValueError("Reviewed source changed")
    previous = Path(read(root / "scope.json")["reference_root"]) / "source_snapshot/highlightjev"
    for name in (
        "official.py",
        "tg_pilot.py",
        "run.py",
        "tg_full.py",
        "tg_m2m4_pilot.py",
        "tg_value_pilot.py",
        "tg_fusion_analysis.py",
    ):
        if file_digest(previous / name) != file_digest(Path(__file__).parent / name):
            raise ValueError("Original inference, rule or fusion implementation changed: " + name)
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
        for name, sha in read(root / "preparation.json")[group].items():
            if file_digest(root / name) != sha:
                raise ValueError("Frozen input/source changed: " + name)
    spec = read(root / "scope.json")
    check_plan(spec)
    add_vendor(spec["vendor"])
    return spec


def cache_audit(formal, repeated, fresh, stats):
    if not len(formal) == len(repeated) == len(fresh) == 5:
        raise ValueError("Require complete five-value cache diagnostics")
    repeat_errors, fresh_errors = [], []
    for a, b, c in zip(formal, repeated, fresh, strict=True):
        for v in (a, b, c):
            independent_probabilities(v, len(a))
        repeat_errors.append(max(abs(x - y) for x, y in zip(a, b, strict=True)))
        fresh_errors.append(max(abs(x - y) for x, y in zip(a, c, strict=True)))
    return {
        "cached_gate_passed": max(repeat_errors) <= 1e-5
        and stats["misses"] == 1
        and stats["queries"] == 11
        and stats["hits"] == 10,
        "repeat_max_abs_error": max(repeat_errors),
        "fresh_max_abs_error": max(fresh_errors),
        "repeat_errors_by_question": repeat_errors,
        "fresh_errors_by_question": fresh_errors,
        "formal_all_cache_hits": True,
        "cache": dict(stats),
        "cross_path_equivalence_claimed": False,
    }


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
    backend, completed, current = None, [], None
    try:
        processor = load_processor(spec["model"])
        for row in [r for r in spec["cases"] if r["shard"] == index]:
            current = row["key"]
            atomic(
                folder / "progress.json",
                {
                    "phase": "loading_input",
                    "case": current,
                    "completed": len(completed),
                    "attempts": ledger.attempts,
                    "time": time.time(),
                },
            )
            inputs, output = root / "inputs" / current, root / "cases" / current
            output.mkdir(parents=True, exist_ok=False)
            record, contracts = read(inputs / "input.json"), read(inputs / "tg_contracts.json")
            if (
                file_digest(inputs / "pixels.npy")
                != read(inputs / "cpu_complete.json")["files"]["pixels.npy"]
            ):
                raise ValueError("Input pixels changed")
            pixels = torch.from_numpy(np.load(inputs / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Tensor hash differs from old run")
            if backend is None:
                backend = TGBackend(spec["model"], processor, record, pixels, spec["context"])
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
                    or backend.prefix_sha256 != c["visual_prefix_sha256"]
                ):
                    raise ValueError("Frozen TG contract changed")
            atomic(
                folder / "progress.json",
                {
                    "phase": "tg_inference",
                    "case": current,
                    "completed": len(completed),
                    "attempts": ledger.attempts,
                    "time": time.time(),
                },
            )
            with torch.no_grad():
                fresh = [ledger(q, "cache_reference_fresh") for q in qs]
                formal, logits = [], []
                with backend.model.video_cache(max_tokens=spec["context"]) as stats:
                    ledger(qs[0], "cache_warmup_new_query")
                    if stats["misses"] != 1 or stats["queries"] != 1:
                        raise ValueError("Unexpected warm-up cache state")
                    for j, q in enumerate(qs):
                        formal.append(ledger(q, "pipeline"))
                        logits.append(list(backend.last_logits))
                        write_json(
                            output / f"formal_{j}.json",
                            {
                                "question": q,
                                "probabilities": formal[-1],
                                "logits": logits[-1],
                                "cache_check_pending": True,
                            },
                        )
                    repeated = [ledger(q, "cache_repeat_after_other_queries") for q in qs]
                    check = cache_audit(formal, repeated, fresh, stats)
                    check.update(prefix_sha256=backend.prefix_sha256, feature_id=backend.feature_id)
                write_json(output / "cache_validation.json", check)
                if not check["cached_gate_passed"]:
                    raise ValueError("Official Cached isolation/repeat gate failed")
            dims = dict(zip(DIMENSIONS, formal, strict=True))
            curves = {"TG5_sport_max": fuse_max(dims), "TG5_sport_mean": mean_fusion(dims)}
            write_json(
                output / "prediction.json",
                {
                    "key": current,
                    "questions": qs,
                    "dimension_probabilities": dims,
                    "logits": logits,
                    "bounds": record["score_bounds"],
                    "times": record["score_times"],
                    "formal_calls": 5,
                    "diagnostic_calls": 11,
                    "control_model_calls": 0,
                },
            )
            write_json(
                output / "dense.json",
                {
                    a: project_svh(v, record["score_bounds"], row["duration"], row["n_clips"])
                    for a, v in curves.items()
                },
            )
            files = ["prediction.json", "dense.json", "cache_validation.json"] + [
                f"formal_{i}.json" for i in range(5)
            ]
            write_json(
                output / "complete.json",
                {
                    "status": "complete",
                    "key": current,
                    "attempts": 16,
                    "files": {n: file_digest(output / n) for n in files},
                },
            )
            release_new_pixels(root, current)
            ledger.answers.clear()
            completed.append(current)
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
            raise ValueError("Complete shard ledger differs from frozen budget")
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
        raise RuntimeError("CPU-only post-exit evaluation")
    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if any(worker_is_alive(root, e) for e in exits["exits"].values()):
        raise RuntimeError("Wait for all workers to exit")
    verify_prior(root)
    old = Path(spec["reference_root"])
    predictions, frozen, missing, checks = {}, {}, [], {}
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        controls = read(old / "cases" / key / "dense.json")
        predictions[key] = {a: [r["score"] for r in controls[a]] for a in ARMS[:3]}
        if not (folder / "complete.json").exists():
            missing.append(key)
            predictions[key].update(dict.fromkeys(ARMS[3:]))
            continue
        for name, sha in read(folder / "complete.json")["files"].items():
            if file_digest(folder / name) != sha:
                raise ValueError("Saved output changed")
            frozen[str(folder / name)] = sha
        pred, record = read(folder / "prediction.json"), read(root / "inputs" / key / "input.json")
        if pred["questions"] != questions(row) or pred["bounds"] != record["score_bounds"]:
            raise ValueError("Saved new query or timeline differs")
        dense = {
            a: project_svh(v, pred["bounds"], row["duration"], row["n_clips"])
            for a, v in zip(
                ARMS[3:],
                (fuse_max(pred["dimension_probabilities"]), mean_fusion(pred["dimension_probabilities"])),
                strict=True,
            )
        }
        if dense != read(folder / "dense.json"):
            raise ValueError("New probability projections differ")
        checks[key] = read(folder / "cache_validation.json")
        if not checks[key]["cached_gate_passed"]:
            raise ValueError("Completed video failed Cached gate")
        predictions[key].update({a: [r["score"] for r in v] for a, v in dense.items()})
    write_json(
        root / "prediction_freeze.json",
        {
            "files": frozen,
            "missing": missing,
            "denominator": 35,
            "labels_opened": False,
            "control_model_calls": 0,
        },
    )
    binding = read(root / "evaluation_binding.json")
    if file_digest(binding["labels_path_for_separate_evaluation"]) != binding["labels_sha256"]:
        raise ValueError("Labels changed")
    labels = {
        r["vid"]: r["saliency_scores"] for r in read(Path(binding["labels_path_for_separate_evaluation"]))
    }
    definition = importlib.util.spec_from_file_location("svh_frozen_eval", root / "svhighlights_eval.py")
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
    old_result = read(old / "results.json")
    if any(
        per_case[r["key"]][a] != old_result["per_case"][r["key"]][a] for r in spec["cases"] for a in ARMS[:3]
    ):
        raise ValueError("Old controls did not reproduce exactly")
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
    for group, rows in groups.items():
        values = {}
        for arm in ARMS:
            valid = [r for r in rows if predictions[r["key"]][arm] is not None]
            m = (
                official_metrics(official, {r["vid"]: predictions[r["key"]][arm] for r in valid}, labels)
                if valid
                else dict.fromkeys(METRICS, 0.0)
            )
            values[arm] = {k: v * len(valid) / len(rows) for k, v in m.items()}
        summaries[group] = {"n": len(rows), "metrics": values}
    pairs = (
        (ARMS[3], ARMS[0]),
        (ARMS[4], ARMS[0]),
        (ARMS[3], ARMS[1]),
        (ARMS[4], ARMS[2]),
        (ARMS[4], ARMS[3]),
    )
    paired = {
        a + "_minus_" + b: {
            m: paired_cluster_interval(
                [per_case[r["key"]][a][m] - per_case[r["key"]][b][m] for r in spec["cases"]],
                [r["source_video_id"] for r in spec["cases"]],
            )
            for m in METRICS
        }
        for a, b in pairs
    }
    phases, ledger_hashes, tokens, attempts, successes = Counter(), {}, 0, 0, 0
    for path in root.glob("shard_*/requests.jsonl"):
        ledger_hashes[str(path)] = file_digest(path)
        for event in (json.loads(line) for line in path.read_text().splitlines()):
            if event["status"] == "started":
                attempts += 1
                tokens += event["input_tokens"]
                phases[event["phase"]] += 1
                if ":TG:original_query" in event["question"]["id"]:
                    raise ValueError("A reused control was rerun")
            successes += event["status"] == "complete"
    if not missing and (
        attempts != successes
        or attempts != 560
        or tokens != read(root / "cpu_contracts.json")["exact_total_logical_tokens"]
    ):
        raise ValueError("Complete-run cost mismatch")
    result = {
        "status": "complete" if not missing else "incomplete",
        "completed": 35 - len(missing),
        "fixed_denominator": 35,
        "missing": missing,
        "groups": summaries,
        "per_case": per_case,
        "paired": paired,
        "cache_checks": checks,
        "cost": {
            "attempts": attempts,
            "successes": successes,
            "logical_input_tokens": tokens,
            "phases": dict(phases),
            "gpu_seconds": exits["gpu_seconds"],
            "worker_starts": exits["worker_starts"],
            "retries": 0,
            "ledger_sha256": ledger_hashes,
        },
        "old_cost": old_result["cost"],
        "control_model_calls": 0,
        "old_outputs_unchanged": True,
        "official_all320_result": False,
    }
    write_json(root / "results.json", result)
    text = report_text(result, root)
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
            "control_model_calls": 0,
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
        json.dumps({"completed": result["completed"], "all35": summaries["all35"]}, ensure_ascii=False),
        flush=True,
    )


def report_text(result, root):
    lines = [
        "# SVHighlights35：加入运动类别后的五维 TG 结果",
        "",
        f"状态：{result['status']}；完成 {result['completed']}/35。旧单 query 与旧五维直接复用。",
        "",
        "| 范围 | 方法 | mAP | Hit1 | Hitk | IoU |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for group, summary in result["groups"].items():
        for a, m in summary["metrics"].items():
            lines.append("| " + group + " | " + a + " | " + " | ".join(f"{m[k]:.2f}" for k in METRICS) + " |")
    lines += [
        "",
        "## 对照与边界",
        "",
        "唯一条件变化：五维明确绑定原运动高光任务；M2/M4正文、模型、原512帧、PTS、像素、时间网格和max/mean均不变。",
        "全部新五维正式调用均为官方Cached命中；新query预热、fresh对照与重复检查单独计账，未重跑旧单query。",
        "新增任务前缀改变少量文本长度；结果不能单独归因为运动名称词语本身。五维输出仍是匹配概率，不是统一校准价值等级。",
        "全部35场已经用于诊断；这是同集修正验证，不是未见测试集泛化结果，也不是官方320场全量结果。",
        "技术失败保留完整35分母，给予零指标贡献；详细逐场/分运动和配对区间见results.json。",
        "",
        "## 成本",
        "",
        f"新请求 {result['cost']['attempts']}/560；成功 {result['cost']['successes']}；逻辑输入token {result['cost']['logical_input_tokens']:,}；GPU生命周期 {result['cost']['gpu_seconds']:.3f} 秒。",
        "完整计划为175正式+175fresh+175重复+35新query缓存预热；零重试，旧对照模型调用0。",
        "旧账630请求、13,310,175逻辑输入token、850.455 GPU秒单独保留。",
        "",
        f"原始产物：`{root}`。",
        f"轻量归档：`{ARCHIVE}`。",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("prepare", "preprocess", "freeze", "queue", "worker", "evaluate"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--shard", type=int)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.root, args.reference)
    elif args.action == "worker":
        worker(args.root, args.shard)
    elif args.action == "queue":
        from .tg_full import queue

        queue(args.root, verify_fn=verify, module="highlightjev.tg_svh_sport")
    else:
        globals()[args.action](args.root)


if __name__ == "__main__":
    main()
