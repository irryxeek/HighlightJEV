"""Bounded original-L1 full run with one CPU prefetcher per GPU and durable per-video outputs."""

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

from .campaign import atomic, read
from .contracts import file_digest, write_json
from .dataset_input import prepare_case
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .prompt_resume import continuation_gate, save_case
from .run import Ledger, gpu_status


def prepare_one(root, key):
    """Separate CPU process; bounded cache reuse is only for this frozen run."""
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    root = Path(root)
    folder = root / "inputs" / key
    receipt_path = folder / "cpu_complete.json"
    if receipt_path.exists():
        receipt = read(receipt_path)
        for name, sha in receipt["files"].items():
            if file_digest(folder / name) != sha:
                raise ValueError("Prepared input changed: " + key)
        return {"status": "prepared", "receipt": receipt}
    try:
        return {"status": "prepared", "receipt": prepare_case(root, key)}
    except ValueError as exc:
        # Explicit input failures remain in the complete evaluation denominator.
        data_errors = ("Media does not cover", "Nominal/decoded PTS mismatch", "Nonmonotonic PTS",
                       "Missing video PTS", "Empty video", "Video does not cover any requested sample")
        if not any(s in str(exc) for s in data_errors):
            raise
        failure = {"status": "input_failure", "key": key, "error": str(exc), "model_calls": 0,
                   "traceback": traceback.format_exc(), "metric_policy": "zero_credit_full_available_denominator"}
        folder.mkdir(parents=True, exist_ok=True)
        write_json(folder / "input_failure.json", failure)
        return failure


def preflight(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preflight required")
    spec = read(root / "scope.json")
    first = [next(r for r in spec["cases"] if r["shard"] == i and not r["reuse"]) for i in range(4)]
    context = multiprocessing.get_context("spawn")
    with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=context) as pool:
        results = list(pool.map(prepare_one, [str(root)] * 4, [r["key"] for r in first]))
    if any(r["status"] != "prepared" for r in results):
        raise ValueError("First-input preflight failed before any GPU start")
    write_json(root / "preflight.json", {"cases": [r["key"] for r in first], "results": results,
        "new_model_calls": 0, "gpu_allocations": 0, "remaining_inputs": "CPU-frozen one video ahead before inference"})


def freeze(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only freeze required")
    spec = read(root / "scope.json")
    if not (root / "preflight.json").exists() or (root / "preparation.json").exists():
        raise ValueError("Run preflight once, then freeze once")
    for name, sha in read(root / "model_manifest.json").items():
        if file_digest(Path(spec["model"]) / name) != sha:
            raise ValueError("Model weights changed")
    reused_checks = {}
    for row in (r for r in spec["cases"] if r["reuse"]):
        source = Path(row["reuse"])
        first = read(root / "inputs" / row["key"] / "questions.json")[0]["question"]["id"]
        values = {}
        with (source.parent / "requests.jsonl").open() as stream:
            for line in stream:
                r = json.loads(line)
                if r["status"] == "complete" and r["question"]["id"] == first:
                    if r["phase"] in values:
                        raise ValueError("Ambiguous reused reference")
                    values[r["phase"]] = r["probabilities"]
        check = continuation_gate(values["pipeline"], values["cache_repeat_after_other_questions"],
                                  values["cache_reference_fresh"], read(source / "cache_validation.json")["cache"])
        if not check["cached_gate_passed"]:
            raise ValueError("Reused pilot Cached check failed")
        reused_checks[row["key"]] = check | {"source_ledger_sha256": file_digest(source.parent / "requests.jsonl")}
    write_json(root / "reused_cache_diagnostics.json", reused_checks)
    source = root / "source_snapshot" / "highlightjev"
    source.mkdir(parents=True)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, source / p.name)
    frozen = {"sources": {str(p.relative_to(root)): file_digest(p) for p in source.glob("*.py")},
        "files": {p.name: file_digest(p) for p in root.iterdir() if p.is_file() and p.suffix in (".json", ".md")},
        "model_checked_before_launch": True, "new_model_calls": 0, "gpu_allocations": 0}
    write_json(root / "preparation.json", frozen)
    print(json.dumps({"frozen_source_files": len(frozen["sources"]), "scope_sha256": file_digest(root / "scope.json")}), flush=True)


def verify_frozen(root):
    for group in ("sources", "files"):
        for name, sha in read(root / "preparation.json")[group].items():
            if file_digest(root / name) != sha:
                raise ValueError("Frozen full-run input/source changed: " + name)
    spec = read(root / "scope.json")
    if not spec["execution_authorized"] or not spec["no_new_M2_M4"] or spec["retries"] != 0:
        raise ValueError("Unexpected method or authorization")
    add_vendor(spec["vendor"])
    return spec


def release_new_pixels(root, key):
    """Only this run's reconstructible scratch tensor can be removed, after completion."""
    root = Path(root).resolve()
    folder, output = root / "inputs" / key, root / "cases" / key
    complete = read(output / "complete.json")
    if complete.get("status") != "complete":
        raise ValueError("Cannot release pixels before successful completion")
    for name, sha in complete["files"].items():
        if file_digest(output / name) != sha:
            raise ValueError("Cannot release pixels before a durable verified prediction")
    pixel = folder / "pixels.npy"
    receipt = read(folder / "cpu_complete.json")
    if (pixel.is_symlink() or not pixel.resolve().is_relative_to(root / "inputs")
            or pixel.stat().st_nlink != 1 or file_digest(pixel) != receipt["files"]["pixels.npy"]):
        raise ValueError("Refuse to remove shared, external or mutated pixels")
    release = {"path": str(pixel), "sha256": receipt["files"]["pixels.npy"], "bytes": pixel.stat().st_size,
        "prediction_receipt_sha256": file_digest(output / "complete.json"),
        "retention": "temporary derived array; original video, exact PTS, hashes, contracts and source retained"}
    write_json(folder / "pixel_release_authorized.json", release)
    pixel.unlink()
    write_json(folder / "pixel_release_complete.json", release | {"released": True})


def worker(root, index):
    spec = verify_frozen(root)
    uuid = read(root / "launch.json")["gpu_uuids"][index]
    if os.environ.get("CUDA_VISIBLE_DEVICES") != uuid:
        raise RuntimeError("Use the bounded launcher")
    shard = root / f"shard_{index}"
    shard.mkdir(exist_ok=False)
    write_json(shard / "started.json", {"pid": os.getpid(), "time": time.time(), "gpu_uuid": uuid})
    atomic(shard / "progress.json", {"phase": "loading", "time": time.time(), "completed": 0, "attempts": 0})
    rows = [r for r in spec["cases"] if r["shard"] == index and not r["reuse"]]
    pool = concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
    future = pool.submit(prepare_one, str(root), rows[0]["key"])
    import numpy as np
    import torch

    count = spec["max_attempts_per_shard"][index]
    ledger = Ledger(shard / "requests.jsonl", None, {"max_attempts": count,
        "max_logical_input_tokens": count * spec["context"], "max_worker_seconds": spec["max_seconds_per_worker"]})
    backend, completed, failures, consecutive_failures, current = None, [], [], 0, None
    try:
        processor = load_processor(spec["model"])
        for position, row in enumerate(rows):
            current = row["key"]
            if shutil.disk_usage(root).free < spec["min_free_disk_bytes"]:
                raise RuntimeError("Insufficient free space for durable full-run outputs")
            result = future.result(timeout=spec["max_cpu_case_seconds"])
            if position + 1 < len(rows):
                future = pool.submit(prepare_one, str(root), rows[position + 1]["key"])
            folder, output = root / "inputs" / current, root / "cases" / current
            output.mkdir(parents=True)
            if result["status"] == "input_failure":
                write_json(output / "failure.json", result)
                failures.append(current)
                consecutive_failures += 1
                atomic(shard / "progress.json", {"phase": "input_failure", "case": current, "completed": len(completed),
                    "failed_inputs": failures, "attempts": ledger.attempts, "time": time.time()})
                if consecutive_failures >= 3:
                    raise RuntimeError("Three consecutive input failures: stop to investigate")
                continue
            consecutive_failures = 0
            record, items = read(folder / "input.json"), read(folder / "questions.json")
            pixels = torch.from_numpy(np.load(folder / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Pixel contract changed")
            for item, contract in zip(items, read(folder / "input_contract.json"), strict=True):
                if tensor_digest(make_batch(processor, record, item["question"], spec["context"])["input_ids"]) != contract["input_ids_sha256"]:
                    raise ValueError("Tokenizer contract changed")
            if backend is None:
                backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                ledger.backend = backend
                write_json(shard / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            first = items[0]["question"]
            start_attempt = ledger.attempts + 1
            with torch.no_grad():
                fresh = ledger(first, "cache_reference_fresh")
                with backend.model.video_cache(max_tokens=spec["context"]) as stats:
                    for offset, item in enumerate(items):
                        ledger(item["question"])
                        if offset % 25 == 0:
                            atomic(shard / "progress.json", {"phase": "scoring", "case": current,
                                "dataset": row["dataset"], "completed": len(completed), "failed_inputs": failures,
                                "questions_this_case": offset + 1, "questions_total": len(items),
                                "attempts": ledger.attempts, "attempt_limit": count, "time": time.time()})
                    repeated = ledger(first, "cache_repeat_after_other_questions")
                    check = continuation_gate(ledger.answers[first["id"]], repeated, fresh, stats)
                    check.update(cache=dict(stats), feature_id=backend.feature_id, prefix_sha256=backend.prefix_sha256)
                    write_json(output / "cache_validation.json", check)
                    if not check["cached_gate_passed"] or stats["queries"] != len(items) + 1:
                        raise ValueError("Cached repeat/isolation hard check failed")
                save_case(output, row, items, ledger.answers, check, 0)
            write_json(output / "cost.json", {"shard": index, "first_attempt": start_attempt,
                "last_attempt": ledger.attempts, "attempts": ledger.attempts - start_attempt + 1,
                "reused": False, "question_count": len(items)})
            release_new_pixels(root, current)
            ledger.answers.clear()
            completed.append(current)
            atomic(shard / "progress.json", {"phase": "between_videos", "case": None, "completed": len(completed),
                "failed_inputs": failures, "attempts": ledger.attempts, "attempt_limit": count, "time": time.time()})
        expected = sum(r["new_attempts"] for r in rows if r["key"] not in failures)
        if ledger.attempts != expected or ledger.successes != expected:
            raise ValueError("Final request denominator disagrees with complete/failed inputs")
        write_json(shard / "complete.json", {"completed_cases": completed, "input_failures": failures,
            "attempts": ledger.attempts, "successes": ledger.successes, "logical_input_tokens": ledger.tokens,
            "peak_allocated_bytes": torch.cuda.max_memory_allocated(), "ledger_sha256": file_digest(ledger.path)})
    except BaseException as exc:
        write_json(shard / "failure.json", {"case": current, "error": repr(exc), "traceback": traceback.format_exc(),
            "completed_cases": completed, "input_failures": failures, "attempts": ledger.attempts,
            "logical_input_tokens": ledger.tokens, "automatic_retry": False})
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def kill_owned(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def run_bytes(root):
    total = 0
    for p in root.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except FileNotFoundError:
            continue  # An owned worker can release its temporary tensor concurrently.
    return total


def launch(root, uuids):
    spec = verify_frozen(root)
    if len(uuids) != 4 or len(set(uuids)) != 4:
        raise ValueError("Four distinct idle GPUs required")
    for name, sha in read(root / "model_manifest.json").items():
        if file_digest(Path(spec["model"]) / name) != sha:
            raise ValueError("Model changed after freeze")
    before = [gpu_status(u) for u in uuids]
    with (root / "launch.json").open("x") as f:
        json.dump({"gpu_uuids": uuids, "before": before, "time": time.time(),
                   "freeze_sha256": file_digest(root / "preparation.json")}, f, indent=2)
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
            p = subprocess.Popen([sys.executable, "-m", "highlightjev.full_l1", "worker", "--root", str(root),
                                  "--shard", str(i)], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            processes[i] = (p, start)
    except BaseException as exc:
        stop = "launch_failed"
        write_json(root / "launch_failure.json", {"error": repr(exc), "started_shards": list(processes), "retry": False})
    last_size_check = 0
    while len(exits) != len(processes):
        if time.monotonic() - last_size_check > 300:
            size = run_bytes(root)
            last_size_check = time.monotonic()
            if size > spec["max_new_run_bytes"] or shutil.disk_usage(root).free < spec["min_free_disk_bytes"]:
                stop = stop or "disk_limit"
        for i, (p, start) in processes.items():
            if i in exits:
                continue
            code, elapsed = p.poll(), time.monotonic() - start
            folder = root / f"shard_{i}"
            if (folder / "failure.json").exists():
                stop = stop or f"shard_{i}_failed"
            progress = folder / "progress.json"
            if code is None and progress.exists() and time.time() - progress.stat().st_mtime > spec["max_stall_seconds"]:
                stop = stop or f"shard_{i}_stalled"
            if code is None and (stop or elapsed >= spec["max_seconds_per_worker"]):
                stop = stop or "worker_lifecycle_limit"
                kill_owned(p.pid)
                code = p.wait()
            if code is not None:
                if code != 0:
                    stop = stop or f"shard_{i}_exit_{code}"
                    kill_owned(p.pid)  # Also remove owned CPU-prefetch children, never external processes.
                exits[i] = {"worker_pid": p.pid, "exit_code": code, "worker_lifecycle_seconds": elapsed,
                    "gpu_uuid": uuids[i], "stop_reason": stop, "worker_starts": 1}
                write_json(root / f"exit_{i}.json", exits[i])
        atomic(root / "status.json", {"phase": "stopping" if stop else "running", "stop_reason": stop,
            "exited_shards": list(exits), "time": time.time(), "reused_cases": 10,
            "shards": {str(i): read(root / f"shard_{i}/progress.json")
                       for i in processes if (root / f"shard_{i}/progress.json").exists()}})
        if len(exits) != len(processes):
            time.sleep(5)
    for log in logs:
        log.close()
    success = len(exits) == 4 and all(e["exit_code"] == 0 for e in exits.values())
    write_json(root / "all_workers_exited.json", {"exits": exits,
        "gpu_seconds": sum(e["worker_lifecycle_seconds"] for e in exits.values()),
        "status": "complete" if success else "stopped"})
    if success:
        atomic(root / "status.json", {"phase": "cpu_evaluation", "time": time.time()})
        env = dict(os.environ, CUDA_VISIBLE_DEVICES="",
            PYTHONPATH=str(root / "source_snapshot") + ":/ssd/linyifei/longvt-repro/pdr_mem/tools/qfvs_inspection")
        with (root / "evaluation.log").open("x") as log:
            result = subprocess.run(["/ssd/linyifei/longvt-repro/env/inference/bin/python", "-m", "highlightjev.full_eval",
                                     "--root", str(root)], env=env, stdout=log, stderr=subprocess.STDOUT, timeout=7200)
        atomic(root / "status.json", {"phase": "complete" if result.returncode == 0 else "evaluation_failed",
                                      "evaluation_exit_code": result.returncode, "time": time.time()})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("preflight", "freeze", "launch", "worker"))
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--shard", type=int)
    p.add_argument("--gpu-uuids", nargs="+")
    args = p.parse_args()
    if args.action == "worker":
        worker(args.root, args.shard)
    elif args.action == "launch":
        launch(args.root, args.gpu_uuids or [])
    else:
        {"preflight": preflight, "freeze": freeze}[args.action](args.root)
