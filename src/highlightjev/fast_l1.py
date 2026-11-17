"""Reviewed continuation: drain at complete-video boundaries; never rerun completed scores."""

import argparse
import concurrent.futures
import json
import multiprocessing
import os
import shutil
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

from .batched_qa import PreparedQA, compare_outputs, install_batched_suffix, length_batches
from .campaign import atomic, read
from .contracts import digest, file_digest, write_json
from .full_l1 import prepare_one, release_new_pixels, run_bytes
from .official import OfficialCachedBackend, add_vendor, load_processor, tensor_digest
from .prompt_resume import continuation_gate, save_case
from .run import BudgetExceeded, gpu_status


def alive(pid):
    p = Path(f"/proc/{pid}/stat")
    return p.exists() and p.read_text().split(") ", 1)[1].split()[0] != "Z"


def check_process(pid, root, role):
    cmd = Path(f"/proc/{pid}/cmdline").read_bytes().decode().split("\0")
    if "highlightjev.full_l1" not in cmd or str(root) not in cmd or role not in cmd:
        raise ValueError("Refuse to signal an unowned process")


def ledger_summary(path):
    attempts, successes, tokens, pending, last = 0, 0, 0, {}, None
    if not path.exists():
        return dict(attempts=0, successes=0, logical_input_tokens=0, pending=[], last=None)
    with path.open() as stream:
        for line in stream:
            r = json.loads(line)
            if r["status"] == "started":
                if r["attempt"] != attempts + 1:
                    raise ValueError("Non-contiguous attempt ledger")
                attempts += 1
                tokens += r["input_tokens"]
                pending[r["attempt"]] = r
            elif r["status"] == "complete":
                started = pending.pop(r["attempt"])
                if any(started[k] != r[k] for k in ("question_sha256", "phase", "input_tokens")):
                    raise ValueError("Started/completed input mismatch")
                successes += 1
                last = r
            else:
                raise ValueError("Retain failure and review it; do not silently retry")
    return dict(attempts=attempts, successes=successes, logical_input_tokens=tokens,
                pending=list(pending.values()), last=last)


def drain(previous, root):
    """Pause only owned processes after finishing their current complete video."""
    if root.exists():
        raise FileExistsError("Use a fresh, versioned optimization root")
    root.mkdir(parents=True)
    parent = int((previous / "parent.pid").read_text())
    starts = {str(i): read(previous / f"shard_{i}/started.json") for i in range(4)}
    check_process(parent, previous, "launch")
    for item in starts.values():
        check_process(item["pid"], previous, "worker")
    initial = {str(i): read(previous / f"shard_{i}/progress.json")["completed"] for i in range(4)}
    write_json(root / "handoff_request.json", {"client_date": "2026-11-13", "previous": str(previous),
        "authorization": "User requested faster independent QA batching; preserve inputs/rules and completed results",
        "parent": parent, "workers": starts, "initial_completed": initial,
        "action": "finish each current video, preserve ledger, then replace owned workers", "time": time.time()})
    stopped, paused, receipts = set(), set(), {}
    os.kill(parent, signal.SIGSTOP)
    deadline = time.monotonic() + 900
    try:
        while len(stopped) < 4:
            if time.monotonic() > deadline:
                raise TimeoutError("No safe video boundary within 900 seconds")
            for key, item in starts.items():
                if key in stopped:
                    continue
                progress = read(previous / f"shard_{key}/progress.json")
                if progress["completed"] <= initial[key]:
                    continue
                check_process(item["pid"], previous, "worker")
                os.kill(item["pid"], signal.SIGSTOP)
                paused.add(key)
                time.sleep(.03)
                path = previous / f"shard_{key}/requests.jsonl"
                summary = ledger_summary(path)
                last = summary["last"]
                last_key = last["question"]["id"].split(":", 1)[0] if last else None
                if summary["pending"] or (last_key and not (previous / "cases" / last_key / "complete.json").exists()):
                    os.kill(item["pid"], signal.SIGCONT)
                    paused.remove(key)
                    initial[key] = progress["completed"]
                    continue
                stopped.add(key)
                receipts[key] = {k: v for k, v in summary.items() if k != "last"}
                receipts[key].update(ledger_sha256=file_digest(path), worker_pid=item["pid"],
                    gpu_uuid=item["gpu_uuid"], completed=progress["completed"],
                    worker_lifecycle_seconds=time.time() - item["time"], last_completed_case=last_key)
                atomic(root / "drain_progress.json", {"stopped_at_completed_boundary": sorted(stopped), "time": time.time()})
            time.sleep(.03)
    except BaseException:
        for key in paused:
            os.kill(starts[key]["pid"], signal.SIGCONT)
        os.kill(parent, signal.SIGCONT)
        raise
    for item in starts.values():
        os.killpg(item["pid"], signal.SIGTERM)
        os.killpg(item["pid"], signal.SIGCONT)
    os.kill(parent, signal.SIGTERM)
    os.kill(parent, signal.SIGCONT)
    time.sleep(1)
    for item in starts.values():
        if alive(item["pid"]):
            os.killpg(item["pid"], signal.SIGKILL)
    if alive(parent):
        os.kill(parent, signal.SIGKILL)
    if any(alive(item["pid"]) for item in starts.values()):
        raise RuntimeError("Owned predecessor process did not exit")
    complete = sorted(p.parent.name for p in (previous / "cases").glob("*/complete.json"))
    receipt = {"status": "drained_for_authorized_optimization", "previous": str(previous),
        "next_root": str(root), "shards": receipts, "completed_cases": complete,
        "interrupted_requests": 0, "gpu_seconds": sum(r["worker_lifecycle_seconds"] for r in receipts.values()),
        "parent_pid": parent, "all_owned_processes_exited": True, "time": time.time()}
    write_json(root / "handoff.json", receipt)
    write_json(previous / "handoff_out.json", receipt)
    print(json.dumps({"drained": True, "completed_cases_preserved": len(complete), "interrupted_requests": 0}), flush=True)


def prepare(root):
    handoff = read(root / "handoff.json")
    previous = Path(handoff["previous"])
    old = read(previous / "scope.json")
    if any(alive(r["worker_pid"]) for r in handoff["shards"].values()):
        raise ValueError("Predecessor is still running")
    for group in ("files", "sources"):
        for name, sha in read(previous / "preparation.json")[group].items():
            if file_digest(previous / name) != sha:
                raise ValueError("Predecessor frozen source/input changed")
    (root / "inputs").mkdir()
    (root / "cases").mkdir()
    frozen_completed = {}
    for row in old["cases"]:
        key = row["key"]
        if key in handoff["completed_cases"]:
            source = previous / "cases" / key
            for name, sha in read(source / "complete.json")["files"].items():
                if file_digest(source / name) != sha:
                    raise ValueError("Completed predecessor output changed")
            shutil.copytree(source, root / "cases" / key)
            frozen_completed[key] = {p.name: file_digest(p) for p in source.iterdir() if p.is_file()}
        source = previous / "inputs" / key
        if source.exists() and (source / "cpu_complete.json").exists():
            # Completed tensors were already released by the old runner. Pending
            # prefetched arrays are copied, never deleted or hard-linked to old inputs.
            shutil.copytree(source, root / "inputs" / key)
    for name in ("model_manifest.json", "evaluation_binding.json", "reused_cache_diagnostics.json", "excluded_media.json"):
        shutil.copy2(previous / name, root / name)
    for i in range(4):
        target = root / f"shard_{i}"
        target.mkdir()
        source = previous / f"shard_{i}/requests.jsonl"
        if file_digest(source) != handoff["shards"][str(i)]["ledger_sha256"]:
            raise ValueError("Drained ledger changed")
        shutil.copy2(source, target / "requests.jsonl")
    pending = [r for r in old["cases"] if r["key"] not in frozen_completed]
    calibration = [next(r["key"] for r in pending if r["shard"] == 0 and r["dataset"] == ds)
                   for ds in ("qv", "mrhisum")]
    spec = old | {"version": "original_l1_full_batched_continuation_20261113_v1", "previous_run": str(previous),
        "runner": "prepared independent QA; equal-length batches over native Cached states",
        "authorization": "User explicitly requested inference optimization and batching without rerunning completed results",
        "calibration_cases": calibration, "batch_candidates": [4, 8],
        "diagnostic_attempt_limit": 4096, "diagnostic_logical_token_limit": 4096 * old["context"],
        "max_additional_worker_starts": 5, "max_calibration_seconds": 1800,
        "batch_probability_tolerance": .001, "batch_score_tolerance": .005,
        "batch_unknown_and_choice_flips_allowed": 0, "prior_completed_cases": list(frozen_completed),
        "prior_gpu_seconds": handoff["gpu_seconds"], "formal_attempt_ceiling_not_reset": True,
        "max_gpu_seconds_total": old["max_gpu_seconds_total"]}
    write_json(root / "scope.json", spec)
    write_json(root / "preserved_results.json", {"previous": str(previous), "files": frozen_completed,
        "prior_ledger_sha256": {i: r["ledger_sha256"] for i, r in handoff["shards"].items()},
        "completed_formal_predictions_rerun": 0})
    for key in calibration:
        if prepare_one(str(root), key)["status"] != "prepared":
            raise ValueError("Frozen calibration input failed; no replacement subset")
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True)
    for source in Path(__file__).parent.glob("*.py"):
        shutil.copy2(source, target / source.name)
    write_json(root / "preparation.json", {
        "sources": {str(p.relative_to(root)): file_digest(p) for p in target.glob("*.py")},
        "files": {name: file_digest(root / name) for name in ("scope.json", "preserved_results.json", "handoff.json",
            "model_manifest.json", "evaluation_binding.json", "reused_cache_diagnostics.json")},
        "new_model_calls": 0, "calibration_rule": "first pending QV and Mr.HiSum in original shard 0; no labels/scores",
        "original_method_sha256": {name: file_digest(previous / "source_snapshot/highlightjev" / name)
                                    for name in ("prompts.py", "contracts.py", "dataset_input.py", "official.py")}})
    print(json.dumps({"preserved_complete": len(frozen_completed), "remaining": len(pending),
                      "calibration_cases": calibration}), flush=True)


def verify(root):
    frozen = read(root / "preparation.json")
    for group in ("sources", "files"):
        for path, sha in frozen[group].items():
            if file_digest(root / path) != sha:
                raise ValueError("Frozen continuation source/input changed: " + path)
    for name, sha in frozen["original_method_sha256"].items():
        if file_digest(Path(__file__).parent / name) != sha:
            raise ValueError("Original scoring or sampling changed")
    spec = read(root / "scope.json")
    add_vendor(spec["vendor"])
    return spec


class FastLedger:
    """Keep per-QA attempts, but persist each complete batch with two fsyncs."""
    def __init__(self, path, limit, token_limit, seconds=129600):
        self.path = Path(path)
        summary = ledger_summary(self.path)
        if summary["pending"]:
            raise ValueError("Incomplete charged request requires explicit review, not automatic retry")
        self.attempts, self.successes, self.tokens = (summary[k] for k in ("attempts", "successes", "logical_input_tokens"))
        self.limit, self.token_limit, self.seconds = limit, token_limit, seconds
        self.started = time.monotonic()
        self.answers = {}

    def append(self, rows):
        with self.path.open("a") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def call(self, prepared, indices, phase="pipeline"):
        audits = [prepared.audits[i] for i in indices]
        tokens = sum(a["input_tokens"] for a in audits)
        if (self.attempts + len(indices) > self.limit or self.tokens + tokens > self.token_limit
                or time.monotonic() - self.started > self.seconds):
            raise BudgetExceeded("Cumulative formal or separate validation budget exceeded")
        rows = []
        for i, audit in zip(indices, audits, strict=True):
            self.attempts += 1
            q = prepared.questions[i]
            rows.append({"attempt": self.attempts, "phase": phase, "question": q,
                         "question_sha256": digest(q), **audit, "qa_batch_size": len(indices)})
        self.tokens += tokens
        self.append([r | {"status": "started"} for r in rows])
        start = time.monotonic()
        try:
            values = prepared.predict(indices)
        except BaseException as exc:
            self.append([r | {"status": "failed", "error": repr(exc), "batch_seconds": time.monotonic() - start}
                         for r in rows])
            raise
        elapsed = time.monotonic() - start
        self.append([r | {"status": "complete", "probabilities": value,
                          "seconds": elapsed / len(indices), "batch_seconds": elapsed}
                     for r, value in zip(rows, values, strict=True)])
        self.successes += len(indices)
        if phase == "pipeline":
            self.answers.update({r["question"]["id"]: p for r, p in zip(rows, values, strict=True)})
        return values


def backend_case(root, row, processor, backend):
    import numpy as np
    import torch

    folder = root / "inputs" / row["key"]
    record, items = read(folder / "input.json"), read(folder / "questions.json")
    pixels = torch.from_numpy(np.load(folder / "pixels.npy", allow_pickle=False))
    if tensor_digest(pixels) != record["pixels_sha256"]:
        raise ValueError("Frozen pixels changed")
    spec = read(root / "scope.json")
    if backend is None:
        backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
        install_batched_suffix(backend.model)
    else:
        backend.set_video(record, pixels)
    del pixels
    prepared = PreparedQA(backend, items, read(folder / "input_contract.json"))
    return backend, prepared, items


def calibrate(root):
    import torch

    spec = verify(root)
    with (root / "calibration_started.json").open("x") as f:
        json.dump({"pid": os.getpid(), "time": time.time(), "gpu": os.environ["CUDA_VISIBLE_DEVICES"]}, f)
    start, backend, records = time.monotonic(), None, []
    formal = FastLedger(root / "shard_0/requests.jsonl", spec["max_attempts_per_shard"][0],
                        spec["max_attempts_per_shard"][0] * spec["context"])
    diagnostic = FastLedger(root / "batch_validation_requests.jsonl", spec["diagnostic_attempt_limit"],
                            spec["diagnostic_logical_token_limit"], spec["max_calibration_seconds"])
    processor = load_processor(spec["model"])
    try:
        for key in spec["calibration_cases"]:
            row = next(r for r in spec["cases"] if r["key"] == key)
            if (root / "cases" / key).exists():
                raise ValueError("Never rerun a completed case for optimization validation")
            backend, prepared, items = backend_case(root, row, processor, backend)
            write_json(root / "calibration_model_receipt.json", backend.load_audit)
            first_attempt = formal.attempts + 1
            with torch.no_grad():
                fresh = formal.call(prepared, [0], "cache_reference_fresh")[0]
                with backend.model.video_cache(max_tokens=spec["context"]) as stats:
                    tick = time.monotonic()
                    reference = [formal.call(prepared, [i])[0] for i in range(len(items))]
                    serial_seconds = time.monotonic() - tick
                    repeated = formal.call(prepared, [0], "cache_repeat_after_other_questions")[0]
                    check = continuation_gate(reference[0], repeated, fresh, stats)
                    check.update(cache=dict(stats), feature_id=backend.feature_id, prefix_sha256=backend.prefix_sha256)
                    if not check["cached_gate_passed"]:
                        raise ValueError("Native single-question Cached check failed")
                    for size in spec["batch_candidates"]:
                        answers = [None] * len(items)
                        tick = time.monotonic()
                        for group in length_batches(prepared.batches, size):
                            values = diagnostic.call(prepared, group, f"independent_batch_{size}")
                            for index, value in zip(group, values, strict=True):
                                answers[index] = value
                        seconds = time.monotonic() - tick
                        result = compare_outputs(reference, answers, spec["batch_probability_tolerance"], spec["batch_score_tolerance"])
                        result.update(key=key, batch_size=size, seconds=seconds, serial_seconds=serial_seconds,
                                      speedup=serial_seconds / seconds,
                                      peak_allocated_bytes=torch.cuda.max_memory_allocated())
                        records.append(result)
                        atomic(root / "batch_validation_progress.json", {"records": records, "time": time.time()})
                    # Validate the immutable prefix after all parallel continuations.
                    again = diagnostic.call(prepared, [0], "post_batch_cache_isolation")[0]
                    if max(abs(a - b) for a, b in zip(reference[0], again, strict=True)) > 1e-5:
                        raise ValueError("Batched continuations mutated the official prefix")
            output = root / "cases" / key
            output.mkdir()
            save_case(output, row, items, formal.answers, check, 0)
            write_json(output / "cost.json", {"shard": 0, "first_attempt": first_attempt,
                "last_attempt": formal.attempts, "attempts": formal.attempts - first_attempt + 1,
                "reused": False, "formal_execution": "optimized_singleton_original_cached",
                "batch_validation_scores_used_as_predictions": False})
            release_new_pixels(root, key)
            formal.answers.clear()
        passing = [size for size in spec["batch_candidates"]
                   if all(r["passed"] and r["speedup"] > 1 for r in records if r["batch_size"] == size)]
        chosen = max(passing, default=1)
        write_json(root / "batch_validation.json", {"records": records, "selected_batch_size": chosen,
            "diagnostic_attempts": diagnostic.attempts, "diagnostic_tokens": diagnostic.tokens,
            "diagnostic_ledger_sha256": file_digest(diagnostic.path),
            "worker_lifecycle_seconds": time.monotonic() - start, "max_worker_seconds": spec["max_calibration_seconds"],
            "calibration_cases_complete": spec["calibration_cases"],
            "all_dataset_equivalence_claimed": False, "completed_predecessor_cases_rerun": 0,
            "note": "If both batch variants fail fidelity, retain the optimized original singleton path"})
    except BaseException as exc:
        write_json(root / "calibration_failure.json", {"error": repr(exc), "traceback": traceback.format_exc(),
            "diagnostic_attempts": diagnostic.attempts, "formal_attempts_cumulative_shard0": formal.attempts,
            "worker_lifecycle_seconds": time.monotonic() - start, "automatic_retry": False})
        raise


def worker(root, index):
    import torch

    spec = verify(root)
    shard = root / f"shard_{index}"
    with (shard / "started.json").open("x") as f:
        json.dump({"pid": os.getpid(), "time": time.time(), "gpu_uuid": os.environ["CUDA_VISIBLE_DEVICES"]}, f)
    size = read(root / "batch_validation.json")["selected_batch_size"]
    all_rows = [r for r in spec["cases"] if r["shard"] == index and not r["reuse"]]
    done = [r["key"] for r in all_rows if (root / "cases" / r["key"] / "complete.json").exists()]
    failures = [r["key"] for r in all_rows if (root / "cases" / r["key"] / "failure.json").exists()]
    rows = [r for r in all_rows if r["key"] not in done and r["key"] not in failures]
    count = spec["max_attempts_per_shard"][index]
    ledger = FastLedger(shard / "requests.jsonl", count, count * spec["context"])
    atomic(shard / "progress.json", {"phase": "loading", "completed": len(done), "attempts": ledger.attempts,
                                    "batch_size": size, "time": time.time()})
    pool = concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
    future = pool.submit(prepare_one, str(root), rows[0]["key"]) if rows else None
    backend, current, consecutive = None, None, 0
    try:
        processor = load_processor(spec["model"])
        for position, row in enumerate(rows):
            current = row["key"]
            if (root / "cases" / current / "complete.json").exists():
                raise ValueError("Completed output appeared concurrently; do not rerun it")
            if shutil.disk_usage(root).free < spec["min_free_disk_bytes"]:
                raise RuntimeError("Insufficient free space")
            result = future.result(timeout=spec["max_cpu_case_seconds"])
            if position + 1 < len(rows):
                future = pool.submit(prepare_one, str(root), rows[position + 1]["key"])
            output = root / "cases" / current
            output.mkdir()
            if result["status"] == "input_failure":
                write_json(output / "failure.json", result)
                failures.append(current)
                consecutive += 1
                if consecutive >= 3:
                    raise RuntimeError("Three consecutive input failures")
                atomic(shard / "progress.json", {"phase": "input_failure", "case": current,
                    "completed": len(done), "failed_inputs": failures, "attempts": ledger.attempts, "time": time.time()})
                continue
            consecutive = 0
            backend, prepared, items = backend_case(root, row, processor, backend)
            if not (shard / "model_load_receipt.json").exists():
                write_json(shard / "model_load_receipt.json", backend.load_audit | {"batch_size": size})
            first_attempt = ledger.attempts + 1
            with torch.no_grad():
                fresh = ledger.call(prepared, [0], "cache_reference_fresh")[0]
                with backend.model.video_cache(max_tokens=spec["context"]) as stats:
                    # Keep the first-question isolation reference on the original
                    # singleton path; no duplicate formal prediction is made.
                    first = ledger.call(prepared, [0])[0]
                    processed = 1
                    groups = length_batches(prepared.batches[1:], size)
                    for relative in groups:
                        indices = [i + 1 for i in relative]
                        ledger.call(prepared, indices)
                        processed += len(indices)
                        atomic(shard / "progress.json", {"phase": "scoring", "case": current, "dataset": row["dataset"],
                            "completed": len(done), "failed_inputs": failures, "questions_this_case": processed,
                            "questions_total": len(items), "attempts": ledger.attempts, "attempt_limit": count,
                            "batch_size": size, "time": time.time()})
                    repeated = ledger.call(prepared, [0], "cache_repeat_after_other_questions")[0]
                    check = continuation_gate(first, repeated, fresh, stats)
                    check.update(cache=dict(stats), feature_id=backend.feature_id, prefix_sha256=backend.prefix_sha256,
                                 suffix_batch_size=size, optimization_validation=str(root / "batch_validation.json"))
                    if not check["cached_gate_passed"] or stats["queries"] != len(items) + 1:
                        raise ValueError("Official cache isolation/count check failed")
                save_case(output, row, items, ledger.answers, check, 0)
            write_json(output / "cost.json", {"shard": index, "first_attempt": first_attempt,
                "last_attempt": ledger.attempts, "attempts": ledger.attempts - first_attempt + 1,
                "reused": False, "question_count": len(items), "qa_batch_size": size})
            release_new_pixels(root, current)
            ledger.answers.clear()
            done.append(current)
            atomic(shard / "progress.json", {"phase": "between_videos", "case": None, "completed": len(done),
                "failed_inputs": failures, "attempts": ledger.attempts, "batch_size": size, "time": time.time()})
        expected = sum(r["new_attempts"] for r in all_rows if r["key"] not in failures)
        if ledger.attempts != expected or ledger.successes != expected:
            raise ValueError("Cumulative original formal attempts differ from complete scope")
        write_json(shard / "complete.json", {"completed_cases": done, "input_failures": failures,
            "attempts": ledger.attempts, "successes": ledger.successes, "logical_input_tokens": ledger.tokens,
            "peak_allocated_bytes": torch.cuda.max_memory_allocated(), "ledger_sha256": file_digest(ledger.path),
            "predecessor_attempts_included": True, "qa_batch_size": size})
    except BaseException as exc:
        write_json(shard / "failure.json", {"case": current, "error": repr(exc), "traceback": traceback.format_exc(),
            "completed_cases": done, "attempts": ledger.attempts, "logical_input_tokens": ledger.tokens,
            "automatic_retry": False})
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def launch(root, uuids):
    spec = verify(root)
    calibration = read(root / "batch_validation.json")
    calibration_start = read(root / "calibration_started.json")
    if alive(calibration_start["pid"]):
        raise ValueError("Calibration worker must exit before continuation")
    if len(uuids) != 4 or len(set(uuids)) != 4:
        raise ValueError("Exactly four distinct idle GPUs required")
    for name, sha in read(root / "model_manifest.json").items():
        if file_digest(Path(spec["model"]) / name) != sha:
            raise ValueError("Model changed")
    prior = read(root / "handoff.json")["shards"]
    before = [gpu_status(u) for u in uuids]
    with (root / "launch.json").open("x") as f:
        json.dump({"time": time.time(), "gpu_uuids": uuids, "before": before,
            "batch_size": calibration["selected_batch_size"], "calibration_sha256": file_digest(root / "batch_validation.json"),
            "source_freeze_sha256": file_digest(root / "preparation.json")}, f)
    processes, logs, exits, stop = {}, [], {}, None
    try:
        for i, uuid in enumerate(uuids):
            gpu_status(uuid)
            log = (root / f"shard_{i}.log").open("x")
            logs.append(log)
            env = dict(os.environ, CUDA_VISIBLE_DEVICES=uuid, PYTHONPATH=str(root / "source_snapshot"),
                OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", TOKENIZERS_PARALLELISM="false", FLA_INTRACARD_CP="0",
                PYTHONUNBUFFERED="1")
            start = time.monotonic()
            p = subprocess.Popen([sys.executable, "-m", "highlightjev.fast_l1", "worker", "--root", str(root),
                                  "--shard", str(i)], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            processes[i] = (p, start)
    except BaseException as exc:
        stop = "launch_failed"
        write_json(root / "launch_failure.json", {"error": repr(exc), "started_shards": list(processes)})
    last_disk = 0
    while len(exits) < len(processes):
        if time.monotonic() - last_disk > 120:
            if run_bytes(root) > spec["max_new_run_bytes"] or shutil.disk_usage(root).free < spec["min_free_disk_bytes"]:
                stop = stop or "disk_limit"
            last_disk = time.monotonic()
        for i, (p, start) in processes.items():
            if i in exits:
                continue
            elapsed, code = time.monotonic() - start, p.poll()
            total = elapsed + prior[str(i)]["worker_lifecycle_seconds"]
            if i == 0:
                total += calibration["worker_lifecycle_seconds"]
            progress = root / f"shard_{i}/progress.json"
            if (root / f"shard_{i}/failure.json").exists():
                stop = stop or f"shard_{i}_failed"
            if code is None and progress.exists() and time.time() - progress.stat().st_mtime > spec["max_stall_seconds"]:
                stop = stop or f"shard_{i}_stalled"
            if code is None and (stop or total >= spec["max_seconds_per_worker"]):
                stop = stop or "cumulative_worker_time_limit"
                os.killpg(p.pid, signal.SIGKILL)
                code = p.wait()
            if code is not None:
                if code != 0:
                    stop = stop or f"shard_{i}_exit_{code}"
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                exits[i] = {"worker_pid": p.pid, "exit_code": code, "worker_lifecycle_seconds": total,
                    "predecessor_seconds": prior[str(i)]["worker_lifecycle_seconds"],
                    "continuation_seconds": elapsed,
                    "calibration_seconds": calibration["worker_lifecycle_seconds"] if i == 0 else 0,
                    "gpu_uuid": uuids[i], "stop_reason": stop, "worker_starts": 2 + int(i == 0)}
                write_json(root / f"exit_{i}.json", exits[i])
        atomic(root / "status.json", {"phase": "stopping" if stop else "running", "stop_reason": stop,
            "time": time.time(), "batch_size": calibration["selected_batch_size"], "reused_pilot": 10,
            "preserved_predecessor_cases": len(spec["prior_completed_cases"]),
            "shards": {str(i): read(root / f"shard_{i}/progress.json") for i in processes
                       if (root / f"shard_{i}/progress.json").exists()}})
        if len(exits) < len(processes):
            time.sleep(5)
    for log in logs:
        log.close()
    success = len(exits) == 4 and all(x["exit_code"] == 0 for x in exits.values())
    write_json(root / "all_workers_exited.json", {"status": "complete" if success else "stopped",
        "exits": exits, "gpu_seconds": sum(x["worker_lifecycle_seconds"] for x in exits.values()),
        "includes_predecessor_and_calibration": True})
    if success:
        atomic(root / "status.json", {"phase": "cpu_evaluation", "time": time.time()})
        env = dict(os.environ, CUDA_VISIBLE_DEVICES="",
            PYTHONPATH=str(root / "source_snapshot") + ":/ssd/linyifei/longvt-repro/pdr_mem/tools/qfvs_inspection")
        with (root / "evaluation.log").open("x") as log:
            done = subprocess.run(["/ssd/linyifei/longvt-repro/env/inference/bin/python", "-m", "highlightjev.full_eval",
                "--root", str(root)], env=env, stdout=log, stderr=subprocess.STDOUT, timeout=7200)
        if done.returncode == 0:
            write_json(root / "optimization_costs.json", {
                "formal_costs": "results.json includes original and continuation formal attempts without reset",
                "additional_validation_attempts": calibration["diagnostic_attempts"],
                "additional_validation_tokens": calibration["diagnostic_tokens"],
                "validation_gpu_included_in_lifecycle_total": True,
                "cumulative_attempts_including_validation": sum(spec["max_attempts_per_shard"]) + calibration["diagnostic_attempts"],
                "selected_batch_size": calibration["selected_batch_size"], "input_and_scoring_unchanged": True})
            with (root / "REPORT.md").open("a") as f:
                f.write(f"\n推理优化：独立 QA batch={calibration['selected_batch_size']}；保留旧完成预测。"
                        f"额外一致性验证 {calibration['diagnostic_attempts']} 次，单列于 optimization_costs.json；"
                        "GPU生命周期已包含旧运行与验证。不宣称全数据位级一致。\n")
        atomic(root / "status.json", {"phase": "complete" if done.returncode == 0 else "evaluation_failed", "time": time.time()})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("drain", "prepare", "calibrate", "worker", "launch"))
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--previous", type=Path)
    p.add_argument("--shard", type=int)
    p.add_argument("--gpu-uuids", nargs="+")
    args = p.parse_args()
    if args.action == "drain":
        drain(args.previous, args.root)
    elif args.action == "prepare":
        prepare(args.root)
    elif args.action == "calibrate":
        calibrate(args.root)
    elif args.action == "worker":
        worker(args.root, args.shard)
    else:
        launch(args.root, args.gpu_uuids or [])


if __name__ == "__main__":
    main()
