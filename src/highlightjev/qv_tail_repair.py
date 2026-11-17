"""Repair only frozen, zero-call QV failures caused by a partial final 2-second cell."""

import argparse
import concurrent.futures
import json
import math
import multiprocessing
import os
import shutil
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

from .campaign import atomic, read
from .contracts import file_digest, write_json


def tail_contract(annotation, observed, step=2.):
    """A partial final native bin is valid; a wholly missing native bin is not."""
    if not all(math.isfinite(x) and x > 0 for x in (annotation, observed, step)):
        raise ValueError("Finite positive annotation and decoded endpoints required")
    if not math.isclose(annotation / step, round(annotation / step), abs_tol=1e-9):
        raise ValueError("QV annotation extent must be an integer number of native cells")
    if observed > annotation + 1e-6 or observed <= annotation - step + 1e-6:
        raise ValueError("A complete native cell is missing or media exceeds the frozen annotation extent")
    return {"annotation_extent": annotation, "decoded_extent": observed,
        "tail_difference_seconds": annotation - observed, "native_cells": round(annotation / step),
        "observed_native_cells": math.ceil((observed - 1e-9) / step),
        "last_cell_visible_seconds": observed - (annotation - step),
        "last_cell_visible_fraction": (observed - (annotation - step)) / step,
        "entirely_unobserved_l1_windows_removed": max(0, math.ceil(annotation / 3) - math.ceil(observed / 3)),
        "synthetic_frames": 0, "timestamps_rescaled": False}


def annotation_grid(real_cells, annotation, observed):
    """Keep scores over real support; export the same number of native clip IDs."""
    contract = tail_contract(annotation, observed)
    if len(real_cells) != contract["native_cells"]:
        raise ValueError("Cannot fill a missing native clip with an invented score")
    out = []
    for index, cell in enumerate(real_cells):
        nominal_start, nominal_end = index * 2, min(annotation, (index + 1) * 2)
        expected_end = min(observed, nominal_end)
        if cell["start"] != nominal_start or not math.isclose(cell["end"], expected_end, abs_tol=1e-8):
            raise ValueError("Real prediction does not cover the original temporal origin")
        out.append(dict(cell, start=nominal_start, end=nominal_end,
            observed_end=cell["end"], observed_fraction=(cell["end"] - cell["start"]) / (nominal_end - nominal_start),
            nominal_tail_is_nonexistent_media=True if cell["end"] < nominal_end else False))
    return out


def audit_video(row):
    import av

    path = Path(row["video_path"])
    if file_digest(path) != row["media_sha256"]:
        raise ValueError("Original media changed: " + row["key"])
    header = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
        "format=duration,start_time:stream=index,codec_type,start_time,duration,nb_frames,avg_frame_rate,time_base",
        "-of", "json", str(path)], text=True))
    frames, first, previous, end, gaps, missing_pts, nonmonotonic = 0, None, None, None, [], 0, 0
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_type, stream.thread_count = "AUTO", 1
        for frame in container.decode(stream):
            frames += 1
            if frame.pts is None:
                missing_pts += 1
                continue
            stamp = float(frame.pts * frame.time_base)
            if first is None:
                first = stamp
            if previous is not None:
                gaps.append(stamp - previous)
                nonmonotonic += int(stamp < previous - 1e-4)
            previous = stamp
            duration = float(frame.duration * frame.time_base) if frame.duration else 1 / float(stream.average_rate or 30)
            end = stamp - first + duration
    if not frames or missing_pts or nonmonotonic:
        raise ValueError("Incomplete or nonmonotonic decode; do not relax timing checks")
    video_header = next(x for x in header["streams"] if x["codec_type"] == "video")
    count_matches = int(video_header["nb_frames"]) == frames if "nb_frames" in video_header else None
    if count_matches is False:
        raise ValueError("Not all container frames decoded")
    original_failure = Path(row["failure_path"])
    if file_digest(original_failure) != row["failure_sha256"]:
        raise ValueError("Original failure record changed")
    official = path.parents[2] / "videos_official" / path.name
    return {"key": row["key"], "video_path": str(path), "media_sha256": row["media_sha256"],
        "header": header, "decoded_frames": frames, "header_frame_count_matches": count_matches,
        "first_absolute_pts_seconds": first, "last_relative_pts_seconds": previous - first,
        "decoded_end_seconds": end, "max_frame_gap_seconds": max(gaps, default=0),
        "missing_pts": missing_pts, "nonmonotonic_pts": nonmonotonic, "decode_error": None,
        "header_video_duration_error_seconds": end - float(video_header.get("duration", end)),
        "tail_contract": tail_contract(row["duration"], end),
        "separate_official_copy": str(official) if official.exists() else None,
        "separate_official_copy_identical": file_digest(official) == row["media_sha256"] if official.exists() else None}


def audit(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Decode audit must run on CPU")
    frozen = read(root / "frozen_failed_cases.json")
    target = root / "video_audits"
    target.mkdir()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        rows = []
        for result in pool.map(audit_video, frozen["cases"]):
            write_json(target / (result["key"] + ".json"), result)
            rows.append(result)
            print(result["key"], round(result["decoded_end_seconds"], 6), "decoded", flush=True)
    legacy = Path("/home/linyifei/QVHighlights-ZeroShot/manifests/data_audit.json")
    caption_missing = {str(r["qid"]) for r in read(legacy)["missing_tail_clips"]}
    result = {"count": len(rows), "all_decodes_complete": all(r["header_frame_count_matches"] for r in rows),
        "all_26_same_native_clip_count": all(r["tail_contract"]["native_cells"] == r["tail_contract"]["observed_native_cells"] for r in rows),
        "min_tail_gap": min(r["tail_contract"]["tail_difference_seconds"] for r in rows),
        "max_tail_gap": max(r["tail_contract"]["tail_difference_seconds"] for r in rows),
        "unobserved_l1_windows": {r["key"]: r["tail_contract"]["entirely_unobserved_l1_windows_removed"] for r in rows
                                   if r["tail_contract"]["entirely_unobserved_l1_windows_removed"]},
        "legacy_caption_tail_audit_overlap": [r["key"] for r in frozen["cases"] if str(r["qid"]) in caption_missing],
        "legacy_audit_sha256": file_digest(legacy),
        "official_code_evidence": "/ssd/linyifei/longvt-repro/benchmark_sources/moment_detr/standalone_eval/eval.py:212",
        "conclusion": "The 0.25s guard falsely rejected complete native grids with partial final cells; data and evaluator extents differ",
        "limits": "No claim that every dataset duration follows this rounding convention; this verifies these 26 cases",
        "model_calls": 0, "gpu_allocations": 0, "time": time.time()}
    write_json(root / "audit_summary.json", result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


def verify_failed_only(root):
    """Reject already completed cases and retain the exact original failure bytes."""
    frozen = read(root / "frozen_failed_cases.json")
    original = Path(frozen["source"])
    if file_digest(original / "scope.json") != frozen["source_scope_sha256"]:
        raise ValueError("Original inference scope changed")
    if len(frozen["cases"]) != 26 or len({r["key"] for r in frozen["cases"]}) != 26:
        raise ValueError("Repair only the complete frozen 26-case failure set")
    for row in frozen["cases"]:
        folder = original / "cases" / row["key"]
        if (folder / "complete.json").exists() or row["dataset"] != "qv" or row["reuse"]:
            raise ValueError("Never rerun a completed or unrelated case")
        failure = Path(row["failure_path"])
        if (file_digest(failure) != row["failure_sha256"]
                or read(failure).get("model_calls") != 0
                or read(failure).get("status") != "input_failure"):
            raise ValueError("Failure is no longer an unchanged zero-call input failure")
    return frozen, original


def check_preserved(root):
    for path, sha in read(root / "preserved_predictions.json")["files"].items():
        if file_digest(path) != sha:
            raise ValueError("Previously completed prediction changed: " + path)


def prepare(root):
    """No model inference: freeze real endpoints, existing successes and 26 inputs."""
    from .dataset_input import prepare_case

    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU preparation requires CUDA_VISIBLE_DEVICES=''")
    frozen, original = verify_failed_only(root)
    audit_result = read(root / "audit_summary.json")
    if not audit_result["all_decodes_complete"] or not audit_result["all_26_same_native_clip_count"]:
        raise ValueError("Do not repair damaged media by weakening validation")
    old = read(original / "scope.json")
    rows = []
    for row in frozen["cases"]:
        audit_row = read(root / "video_audits" / (row["key"] + ".json"))
        observed = audit_row["decoded_end_seconds"]
        contract = tail_contract(row["duration"], observed)
        count = 5 * math.ceil(observed / old["window_seconds"])
        rows.append(row | {"annotation_duration": row["duration"], "duration": observed,
                           "formal_questions": count, "new_attempts": count + 2, "shard": 0,
                           "tail_contract": contract})
    count = sum(r["new_attempts"] for r in rows)
    # Inherit only model/sampling fields, not the old run's budget or execution state.
    keep = ("model", "model_manifest_sha256", "model_revision", "vendor", "upstream_commit", "fps",
            "max_frames", "visual_tokens", "context", "window_seconds", "max_pts_drift_seconds",
            "prompt_sha256", "unknown", "cache_contract", "min_free_disk_bytes")
    spec = {k: old[k] for k in keep} | {
        "version": "qv_partial_native_tail_repair26_20261113_v1", "source_run": str(original),
        "authorization": "User requested diagnosis and repair of these 26 input failures; completed results must not rerun",
        "execution_authorized": True, "budget_owner": "26 zero-call failures from authorized original-L1 full run, separate repair ledger",
        "cases": rows, "max_attempts": count, "max_logical_input_tokens": count * old["context"],
        "max_generated_tokens": 0, "retries": 0, "max_worker_starts": 1, "max_concurrent_gpus": 1,
        "max_seconds_per_worker": 3600, "max_gpu_seconds_total": 3600, "max_queue_seconds": 21600,
        "max_evaluation_wait_seconds": 21600, "max_stall_seconds": 600, "batch_size": 1,
        "tail_policy": "Questions cover decoded media only; export the same partially observed final native cell with explicit coverage",
        "label_policy": "No new label access before both original and repair inference finish",
        "completed_results_rerun": 0, "no_new_M2_M4": True, "L2_L3_run": False}
    with (root / "scope.json").open("x") as stream:
        json.dump(spec, stream, ensure_ascii=False, indent=2)
    preserved, keys = {}, []
    for receipt in sorted((original / "cases").glob("*/complete.json")):
        data = read(receipt)
        preserved[str(receipt)] = file_digest(receipt)
        for name, sha in data["files"].items():
            path = receipt.parent / name
            if file_digest(path) != sha:
                raise ValueError("Previously completed file failed its original receipt")
            preserved[str(path)] = sha
        keys.append(receipt.parent.name)
    write_json(root / "preserved_predictions.json", {"cases": keys, "files": preserved,
        "scope": "All predictions already complete at CPU preparation, across both datasets", "time": time.time()})
    for name in ("model_manifest.json", "evaluation_binding.json"):
        shutil.copy2(original / name, root / name)
    if shutil.disk_usage(root).free < spec["min_free_disk_bytes"] + 26 * 600_000_000:
        raise RuntimeError("Insufficient free space for CPU input preparation")
    with concurrent.futures.ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(prepare_case, root, row["key"]) for row in rows]
        results = [f.result() for f in futures]
    token_total = 0
    for row, receipt in zip(rows, results, strict=True):
        folder = root / "inputs" / row["key"]
        record = read(folder / "input.json")
        if not math.isclose(record["sampled_duration"], row["duration"], abs_tol=1e-8):
            raise ValueError("Frozen audited endpoint differs from actual model input")
        if receipt["question_count"] != row["formal_questions"] or receipt["cuda_initialized"]:
            raise ValueError("Unexpected question count or GPU initialization")
        tokens = read(folder / "input_contract.json")
        token_total += sum(t["tokens"] for t in tokens) + 2 * tokens[0]["tokens"]
    check_preserved(root)
    write_json(root / "cpu_preparation.json", {"prepared": len(results), "formal_questions": count - 2 * len(rows),
        "cache_diagnostic_questions": 2 * len(rows), "attempts_if_all_complete": count,
        "exact_logical_input_tokens_if_all_complete": token_total,
        "max_context_tokens": max(r["max_tokens"] for r in results), "preserved_complete_cases": len(keys),
        "preserved_files": len(preserved), "new_model_calls": 0, "gpu_allocations": 0,
        "input_receipts": {r["key"]: file_digest(root / "inputs" / r["key"] / "cpu_complete.json") for r in rows}})
    print(json.dumps(read(root / "cpu_preparation.json")), flush=True)


def freeze(root):
    """Run only after CPU review/tests. Original snapshots and failures are never edited."""
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Freeze is CPU-only")
    _, original = verify_failed_only(root)
    spec = read(root / "scope.json")
    check_preserved(root)
    for name, sha in read(root / "model_manifest.json").items():
        if file_digest(Path(spec["model"]) / name) != sha:
            raise ValueError("Original model manifest changed")
    source = root / "source_snapshot" / "highlightjev"
    source.mkdir(parents=True, exist_ok=False)
    original_method = {}
    for previous in (original / "source_snapshot" / "highlightjev").glob("*.py"):
        current = Path(__file__).parent / previous.name
        if not current.exists() or file_digest(previous) != file_digest(current):
            raise ValueError("Unreviewed change to original implementation: " + previous.name)
        original_method[previous.name] = file_digest(previous)
        shutil.copy2(previous, source / previous.name)
    shutil.copy2(__file__, source / Path(__file__).name)
    names = ("scope.json", "frozen_failed_cases.json", "audit_summary.json", "cpu_preparation.json",
             "preserved_predictions.json", "model_manifest.json", "evaluation_binding.json", "cpu_review.json")
    files = {n: file_digest(root / n) for n in names}
    for directory in (root / "video_audits", root / "inputs"):
        files.update({str(p.relative_to(root)): file_digest(p) for p in directory.rglob("*.json")})
    write_json(root / "preparation.json", {"files": files,
        "sources": {str(p.relative_to(root)): file_digest(p) for p in source.glob("*.py")},
        "original_method_unchanged": original_method, "new_model_calls": 0, "gpu_allocations": 0})


def verify_frozen(root):
    for group in ("files", "sources"):
        for name, sha in read(root / "preparation.json")[group].items():
            if file_digest(root / name) != sha:
                raise ValueError("Frozen repair artifact changed: " + name)
    verify_failed_only(root)
    check_preserved(root)
    spec = read(root / "scope.json")
    if not spec["execution_authorized"] or spec["retries"] != 0 or spec["batch_size"] != 1:
        raise ValueError("Repair authorization or singleton scope changed")
    return spec


def worker(root):
    from .batched_qa import PreparedQA
    from .fast_l1 import FastLedger
    from .full_l1 import release_new_pixels
    from .official import OfficialCachedBackend, add_vendor, load_processor, tensor_digest
    from .prompt_resume import continuation_gate, save_case

    spec = verify_frozen(root)
    if os.environ.get("CUDA_VISIBLE_DEVICES") != read(root / "launch.json")["gpu_uuid"]:
        raise RuntimeError("Use the one-start repair launcher")
    directory = root / "worker"
    directory.mkdir(exist_ok=False)
    write_json(directory / "started.json", {"pid": os.getpid(), "time": time.time()})
    add_vendor(spec["vendor"])
    import numpy as np
    import torch

    ledger = FastLedger(directory / "requests.jsonl", spec["max_attempts"], spec["max_logical_input_tokens"],
                        spec["max_seconds_per_worker"])
    backend, completed, current = None, [], None
    try:
        processor = load_processor(spec["model"])
        for row in spec["cases"]:
            current = row["key"]
            folder, output = root / "inputs" / current, root / "cases" / current
            output.mkdir(parents=True, exist_ok=False)
            atomic(directory / "progress.json", {"case": current, "phase": "loading_input", "time": time.time(),
                "completed": len(completed), "attempts": ledger.attempts})
            for name, sha in read(folder / "cpu_complete.json")["files"].items():
                if file_digest(folder / name) != sha:
                    raise ValueError("Frozen input changed before repair inference")
            items, record = read(folder / "questions.json"), read(folder / "input.json")
            pixels = torch.from_numpy(np.load(folder / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Pixel tensor contract changed")
            if backend is None:
                backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                write_json(directory / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            prepared = PreparedQA(backend, items, read(folder / "input_contract.json"))
            first_attempt = ledger.attempts + 1
            with torch.no_grad():
                fresh = ledger.call(prepared, [0], "cache_reference_fresh")[0]
                with backend.model.video_cache(max_tokens=spec["context"]) as stats:
                    for offset in range(len(items)):
                        ledger.call(prepared, [offset])
                        if offset % 25 == 0:
                            atomic(directory / "progress.json", {"case": current, "phase": "scoring",
                                "completed": len(completed), "questions": offset + 1, "total_questions": len(items),
                                "attempts": ledger.attempts, "time": time.time()})
                    repeated = ledger.call(prepared, [0], "cache_repeat_after_other_questions")[0]
                    check = continuation_gate(ledger.answers[items[0]["question"]["id"]], repeated, fresh, stats)
                    check.update(cache=dict(stats), feature_id=backend.feature_id, prefix_sha256=backend.prefix_sha256)
                    write_json(output / "cache_validation.json", check)
                    if not check["cached_gate_passed"] or stats["queries"] != len(items) + 1:
                        raise ValueError("Official Cached repeat or isolation failed; no automatic retry")
                save_case(output, row, items, ledger.answers, check, 0)
            dense = annotation_grid(read(output / "dense.json"), row["annotation_duration"], row["duration"])
            write_json(output / "dense_annotation.json", dense)
            receipt = read(output / "complete.json")
            receipt["files"]["dense_annotation.json"] = file_digest(output / "dense_annotation.json")
            receipt.update(annotation_duration=row["annotation_duration"], observed_duration=row["duration"],
                           tail_contract=row["tail_contract"])
            write_json(output / "complete.json", receipt)
            write_json(output / "cost.json", {"first_attempt": first_attempt, "last_attempt": ledger.attempts,
                "attempts": ledger.attempts - first_attempt + 1, "reused": False, "previous_model_calls": 0})
            release_new_pixels(root, current)
            completed.append(current)
            ledger.answers.clear()
        expected = read(root / "cpu_preparation.json")
        if (ledger.attempts != spec["max_attempts"] or ledger.successes != ledger.attempts
                or ledger.tokens != expected["exact_logical_input_tokens_if_all_complete"]):
            raise ValueError("Repair accounting mismatch")
        check_preserved(root)
        write_json(directory / "complete.json", {"completed_cases": completed, "attempts": ledger.attempts,
            "successes": ledger.successes, "logical_input_tokens": ledger.tokens, "generated_tokens": 0,
            "ledger_sha256": file_digest(ledger.path), "completed_prior_predictions_rerun": 0,
            "peak_allocated_bytes": torch.cuda.max_memory_allocated()})
    except BaseException as exc:
        write_json(directory / "failure.json", {"case": current, "error": repr(exc), "traceback": traceback.format_exc(),
            "completed_cases": completed, "attempts": ledger.attempts, "logical_input_tokens": ledger.tokens,
            "automatic_retry": False})
        raise


def queue(root):
    """CPU waiter; acquire an actually idle GPU without interrupting any existing job."""
    from .run import gpu_status

    spec = verify_frozen(root)
    with (root / "queue_started.json").open("x") as stream:
        json.dump({"pid": os.getpid(), "time": time.time(), "max_worker_starts": 1}, stream)
    deadline, selected, before = time.monotonic() + spec["max_queue_seconds"], None, None
    while time.monotonic() < deadline and selected is None:
        raw = subprocess.check_output(["nvidia-smi", "--query-gpu=uuid", "--format=csv,noheader"], text=True)
        for uuid in raw.splitlines():
            try:
                gpu_status(uuid)
                time.sleep(2)
                before = gpu_status(uuid)
            except RuntimeError:
                continue
            selected = uuid
            break
        if selected is None:
            atomic(root / "status.json", {"phase": "waiting_for_idle_gpu", "pid": os.getpid(),
                "prepared_cases": 26, "new_model_calls": 0, "time": time.time()})
            time.sleep(30)
    if selected is None:
        atomic(root / "status.json", {"phase": "queue_expired", "worker_starts": 0, "time": time.time()})
        return
    verify_frozen(root)
    for name, sha in read(root / "model_manifest.json").items():
        if file_digest(Path(spec["model"]) / name) != sha:
            raise ValueError("Model weights changed after CPU freeze")
    if shutil.disk_usage(root).free < spec["min_free_disk_bytes"]:
        raise RuntimeError("Insufficient disk at launch")
    gpu_status(selected)
    with (root / "launch.json").open("x") as stream:
        json.dump({"gpu_uuid": selected, "before": before, "time": time.time(),
                   "freeze_sha256": file_digest(root / "preparation.json")}, stream)
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=selected, PYTHONPATH=str(root / "source_snapshot"),
        OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", TOKENIZERS_PARALLELISM="false", FLA_INTRACARD_CP="0", PYTHONUNBUFFERED="1")
    start = time.monotonic()
    with (root / "worker.log").open("x") as log:
        process = subprocess.Popen([sys.executable, "-m", "highlightjev.qv_tail_repair", "worker", "--root", str(root)],
            env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        stop = None
        try:
            while process.poll() is None:
                elapsed = time.monotonic() - start
                progress = root / "worker/progress.json"
                if elapsed >= spec["max_seconds_per_worker"] - 5:
                    stop = "GPU lifecycle cap"
                elif progress.exists() and time.time() - progress.stat().st_mtime > spec["max_stall_seconds"]:
                    stop = "No progress within stall cap"
                elif shutil.disk_usage(root).free < spec["min_free_disk_bytes"]:
                    stop = "Disk floor reached"
                if stop:
                    os.killpg(process.pid, signal.SIGKILL)
                    break
                atomic(root / "status.json", {"phase": "running", "worker_pid": process.pid, "gpu_uuid": selected,
                    "gpu_seconds": elapsed, "progress": read(progress) if progress.exists() else None, "time": time.time()})
                time.sleep(5)
        except BaseException:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise
        exit_code = process.wait()
    success = exit_code == 0 and (root / "worker/complete.json").exists()
    write_json(root / "worker_exit.json", {"worker_pid": process.pid, "exit_code": exit_code,
        "status": "complete" if success else "failed", "stop_reason": stop,
        "gpu_seconds": time.monotonic() - start, "worker_starts": 1, "retries": 0})
    if not success:
        atomic(root / "status.json", {"phase": "failed", "automatic_retry": False, "time": time.time()})
        return
    original = Path(spec["source_run"])
    deadline = time.monotonic() + spec["max_evaluation_wait_seconds"]
    while not (original / "optimization_finalized.json").exists():
        atomic(root / "status.json", {"phase": "repair_inference_complete_waiting_for_original_evaluation",
            "completed_repair_cases": 26, "gpu_allocations": 0, "time": time.time()})
        state = read(original / "status.json").get("phase")
        if state in ("evaluation_failed", "stopped", "failed") or time.monotonic() > deadline:
            atomic(root / "status.json", {"phase": "repair_complete_original_evaluation_unavailable",
                "reason": state, "time": time.time()})
            return
        time.sleep(30)
    cpu_python = "/ssd/linyifei/longvt-repro/env/inference/bin/python"
    with (root / "evaluation.log").open("x") as log:
        result = subprocess.run([cpu_python, "-m", "highlightjev.qv_tail_repair", "evaluate", "--root", str(root)],
            env=dict(env, CUDA_VISIBLE_DEVICES=""), stdout=log, stderr=subprocess.STDOUT, timeout=1800)
    atomic(root / "status.json", {"phase": "complete" if result.returncode == 0 else "evaluation_failed", "time": time.time()})


def evaluate(root):
    """Separate CPU overlay: never overwrite the original failure-zero full result."""
    import numpy as np

    from .evaluate_l1 import validate_dense
    from .full_eval import summarize

    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU evaluation only")
    spec = verify_frozen(root)
    original = Path(spec["source_run"])
    if (read(root / "worker_exit.json")["status"] != "complete"
            or not (original / "optimization_finalized.json").exists()):
        raise ValueError("Wait for both inference rounds and original evaluation")
    old_complete = read(original / "complete.json")
    if file_digest(original / "results.json") != old_complete["results_sha256"]:
        raise ValueError("Original final scientific results changed")
    old = read(original / "results.json")
    for name, sha in read(original / "prediction_freeze.json")["files"].items():
        if file_digest(original / name) != sha:
            raise ValueError("Original full-run prediction changed after evaluation")
    scores, prediction_hashes = {}, {}
    for row in spec["cases"]:
        folder = root / "cases" / row["key"]
        for name, sha in read(folder / "complete.json")["files"].items():
            if file_digest(folder / name) != sha:
                raise ValueError("Repaired prediction changed")
            prediction_hashes[str(folder / name)] = sha
        scores[row["key"]] = validate_dense(read(folder / "dense_annotation.json"), row["annotation_duration"], 2)
        if old["case_status"][row["key"]]["status"] != "input_failure":
            raise ValueError("Overlay may only replace original input-failure zeros")
    write_json(root / "prediction_freeze.json", {"files": prediction_hashes,
        "original_prediction_freeze_sha256": file_digest(original / "prediction_freeze.json"),
        "original_results_sha256": file_digest(original / "results.json"), "new_labels_not_yet_read": True})
    binding = read(root / "evaluation_binding.json")
    for name, sha in binding["files_sha256"].items():
        if file_digest(name) != sha:
            raise ValueError("Native evaluation files changed")
    sys.path.insert(0, binding["qv_official_source"])
    from standalone_eval import eval as qv
    if Path(qv.__file__).resolve() != Path(binding["qv_official_source"]) / "standalone_eval/eval.py":
        raise ValueError("Wrong QV evaluator")
    labels = {str(r["qid"]): r for r in (json.loads(line) for line in Path(binding["qv_labels"]).read_text().splitlines())}
    per_case = dict(old["per_case"]["qv"])
    for row in spec["cases"]:
        label = labels[str(row["qid"])]
        if label["vid"] != row["vid"] or label["query"] != row["query"] or label["duration"] != row["annotation_duration"]:
            raise ValueError("QV identity mismatch")
        values = np.asarray(scores[row["key"]])
        truth = qv.mk_gt_scores(label) >= 4
        if len(values) != len(truth):
            raise ValueError("Native QV denominator changed")
        ap = [qv.compute_ap_from_tuple((0, j, truth[:, j], values))[2] for j in range(3)]
        per_case[row["key"]] = dict(per_case[row["key"]], L1_4B={"VeryGood_mAP": 100 * float(np.mean(ap)),
            "VeryGood_Hit1": 100 * float(truth[int(np.argmax(values))].max())})
    rows = [r for r in read(original / "scope.json")["cases"] if r["dataset"] == "qv"]
    if len(rows) != 1550 or len({r["key"] for r in rows}) != 1550:
        raise ValueError("Overlay requires the complete original QV1550 scope")
    summary = summarize(per_case, rows)
    result = {"full_QV_n": 1550, "repaired_input_cases": list(scores), "qv": summary, "per_case": per_case,
        "original_failure_zero_summary": old["summary"]["qv"], "mrhisum": "Unchanged; use original completed result",
        "repair_cost": read(root / "worker/complete.json"), "repair_gpu": read(root / "worker_exit.json"),
        "original_costs": read(original / "optimization_costs.json"), "completed_predictions_rerun": 0,
        "remaining_original_input_failures": [k for k in old["input_failures"] if k not in scores]}
    write_json(root / "results.json", result)
    report = ["# QV 26 条末尾时间域修复结果", "", "26 条原零调用输入失败单独补齐；原成功预测和失败零分报告全部保留。",
        "实际评分只覆盖可见媒体，最后一个不满 2 秒的原生 clip 保留原 ID 和可见比例；未补帧、拉伸时间或伪造分数。", "",
        "| QV1550 指标 | 原失败零分 | 修复后 L1 | 历史 REZE |", "|---|---:|---:|---:|"]
    for metric, value in summary["metrics"]["L1_4B"].items():
        report.append(f"| {metric} | {old['summary']['qv']['metrics']['L1_4B'][metric]:.4f} | {value:.4f} | {summary['metrics']['REZE_8B'][metric]:.4f} |")
    report.extend(["", "这是输入适配修复，不是模型方法增益消融。旧主运行与修复调用独立列账；Mr.HiSum 结果未修改。"])
    (root / "REPORT.md").write_text("\n".join(report) + "\n")
    write_json(root / "complete.json", {"status": "complete", "repaired": 26, "full_qv_denominator": 1550,
        "results_sha256": file_digest(root / "results.json"), "report_sha256": file_digest(root / "REPORT.md"),
        "original_successes_unchanged": True, "completed_predictions_rerun": 0})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "prepare", "freeze", "queue", "worker", "evaluate"))
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    globals()[args.action](args.root)
