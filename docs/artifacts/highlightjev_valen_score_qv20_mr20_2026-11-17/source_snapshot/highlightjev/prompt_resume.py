"""Explicit Cached-only continuation, preserving every charged predecessor attempt."""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

from .campaign import atomic, read, verify
from .contracts import (
    DIMENSIONS,
    Interval,
    ScoredInterval,
    dense_export,
    digest,
    file_digest,
    grade,
    write_json,
)
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .prepare import source_manifest
from .process_guard import worker_is_alive
from .run import Ledger, gpu_status


def continuation_gate(first, repeated, fresh, stats):
    """Cached repeat is the hard check; cross-path differences remain explicit."""
    a, b, c = grade(first), grade(repeated), grade(fresh)
    repeat_error = max(abs(x - y) for x, y in zip(first, repeated, strict=True))
    fresh_error = max(abs(x - y) for x, y in zip(first, fresh, strict=True))
    passed = repeat_error <= 1e-5 and stats["misses"] == 1 and a["unknown"] == b["unknown"]
    return {"cached_gate_passed": passed, "repeat_max_abs_error": repeat_error,
            "fresh_max_abs_error": fresh_error, "original_0_01_gate_passed": passed and fresh_error <= 0.01,
            "fresh_unknown_flip": a["unknown"] != c["unknown"],
            "cached_score": a["score"], "fresh_score": c["score"],
            "cross_path_equivalence_claimed": False}


def collect_reuse(previous, spec):
    data = {r["key"]: {"formal": {}, "fresh": None, "repeat": None} for r in spec["cases"]}
    keys = {i["question"]["id"]: i["question"] for r in spec["cases"]
            for i in read(previous / "inputs" / r["key"] / "questions.json")}
    costs, hashes, interrupted = [], {}, []
    for index in range(4):
        path = previous / f"shard_{index}" / "requests.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        hashes[str(path)] = file_digest(path)
        starts = {r["attempt"]: r for r in rows if r["status"] == "started"}
        complete = {r["attempt"]: r for r in rows if r["status"] == "complete"}
        if len(starts) != len([r for r in rows if r["status"] == "started"]):
            raise ValueError("Duplicate charged predecessor attempt")
        if len(complete) != len([r for r in rows if r["status"] == "complete"]) or not complete.keys() <= starts.keys():
            raise ValueError("Unpaired or duplicate successful predecessor attempt")
        if any(r["status"] == "failed" for r in rows):
            raise ValueError("This continuation is frozen for interrupted requests, not model-error retries")
        for attempt, r in starts.items():
            if attempt not in complete:
                interrupted.append({"shard": index, "attempt": attempt, "question_id": r["question"]["id"],
                                    "phase": r["phase"], "input_tokens": r["input_tokens"]})
        for attempt, r in complete.items():
            q = r["question"]
            start = starts[attempt]
            if any(start[k] != r[k] for k in ("question", "phase", "input_tokens", "question_sha256")):
                raise ValueError("Successful record differs from its reserved request")
            if digest(q) != digest(keys[q["id"]]) or r["question_sha256"] != digest(q):
                raise ValueError("Predecessor question differs from frozen input")
            grade(r["probabilities"])
            item = data[q["id"].split(":", 1)[0]]
            if r["phase"] == "pipeline":
                if q["id"] in item["formal"]:
                    raise ValueError("Duplicate successful predecessor score")
                item["formal"][q["id"]] = r["probabilities"]
            else:
                key = {"cache_reference_fresh": "fresh", "cache_repeat_after_other_questions": "repeat"}[r["phase"]]
                if item[key] is not None:
                    raise ValueError("Duplicate successful reference")
                item[key] = r["probabilities"]
        costs.append({"shard": index, "attempts": len(starts), "successes": len(complete),
                      "unfinished": len(starts) - len(complete),
                      "logical_input_tokens": sum(r["input_tokens"] for r in starts.values())})
    for row in spec["cases"]:
        item = data[row["key"]]
        expected = len(read(previous / "inputs" / row["key"] / "questions.json"))
        item["new_attempts"] = expected - len(item["formal"]) + int(item["fresh"] is None) + int(item["repeat"] is None)
        if item["repeat"] is not None and (len(item["formal"]) != expected or item["fresh"] is None):
            raise ValueError("A repeated reference must follow a complete video")
    return {"cases": data, "prior_costs": costs, "prior_ledger_sha256": hashes,
            "interrupted_requests_to_retry_once": interrupted}


def prepare(root, previous):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preparation required")
    exits = read(previous / "all_workers_exited.json")
    if exits["status"] != "stopped" or any(worker_is_alive(previous, r) for r in exits["exits"].values()):
        raise ValueError("Predecessor workers have not all exited")
    for p, sha in read(previous / "preparation.json")["source_files"].items():
        if file_digest(p) != sha:
            raise ValueError("Original scoring implementation changed")
    spec = read(previous / "scope.json")
    reuse = collect_reuse(previous, spec)
    if (sum(x["attempts"] for x in reuse["prior_costs"]) != 1009
            or len(reuse["interrupted_requests_to_retry_once"]) != 3):
        raise ValueError("Unexpected predecessor accounting; review rather than expanding scope")
    counts = [sum(reuse["cases"][r["key"]]["new_attempts"] for r in spec["cases"] if r["shard"] == i)
              for i in range(4)]
    if counts != [2268, 2254, 1069, 1503]:
        raise ValueError("Changed remaining request denominator")
    if (sum(x["logical_input_tokens"] for x in reuse["prior_costs"]) + sum(counts) * spec["context"] > 199065600
            or exits["gpu_seconds"] + 7200 > 10800):
        raise ValueError("Continuation would exceed the cumulative resource bounds")
    spec.update(version="m2_m4_cached_only_continuation_v2", previous_run=str(previous),
        authorization="User explicitly selected: compare official Cached prompt effects, report cross-path differences separately",
        quality_contract="Cached repeat/prefix/features hard checks; fresh path is diagnostic, not equivalent",
        max_attempts=sum(counts), max_attempts_per_shard=counts, max_cumulative_attempts=8103,
        max_worker_starts=4, max_cumulative_worker_starts=8, max_seconds_per_worker=1800,
        max_gpu_seconds_total=7200, max_cumulative_gpu_seconds=10800,
        max_logical_input_tokens=sum(counts) * spec["context"], max_cumulative_logical_input_tokens=199065600,
        retries=0, predecessor_interrupted_retries=3, prior_gpu_seconds=exits["gpu_seconds"])
    root.mkdir(parents=True, exist_ok=False)
    write_json(root / "scope.json", spec)
    write_json(root / "reuse.json", reuse)
    for name in ("model_manifest.json", "evaluation_binding.json", "baseline_binding.json", "prompt_spec.json",
                 "reference_manifest.json", "input_audit.json", "paired_input_audit.json", "cpu_validation.json"):
        shutil.copy2(previous / name, root / name)
    for row in spec["cases"]:
        source, target = previous / "inputs" / row["key"], root / "inputs" / row["key"]
        target.mkdir(parents=True)
        receipt = read(source / "cpu_complete.json")
        for name, sha in receipt["files"].items():
            if file_digest(source / name) != sha:
                raise ValueError("Frozen treatment inputs changed")
            if name == "pixels.npy":
                os.link(source / name, target / name)
            else:
                shutil.copy2(source / name, target / name)
        shutil.copy2(source / "cpu_complete.json", target / "cpu_complete.json")
        item = reuse["cases"][row["key"]]
        if item["new_attempts"] == 0:
            old = read(previous / f"shard_{row['shard']}" / row["key"] / "cache_validation.json")
            first_id = read(target / "questions.json")[0]["question"]["id"]
            check = continuation_gate(item["formal"][first_id], item["repeat"], item["fresh"], old["cache"])
            if not check["cached_gate_passed"]:
                raise ValueError("Fully reused video fails the user's Cached-only contract")
    files = {str(p.relative_to(root)): file_digest(p) for p in root.rglob("*") if p.is_file()}
    frozen = {"files": files, "source_files": source_manifest(), "prepared": 30, "new_model_calls": 0,
              "gpu_allocations": 0, "prior_attempts": 1009, "reused_successes": 1006}
    write_json(root / "preparation.json", frozen)
    (root / "source_snapshot").mkdir()
    for p in frozen["source_files"]:
        shutil.copy2(p, root / "source_snapshot" / Path(p).name)
    print(json.dumps({"reused_successes": 1006, "new_attempts": sum(counts), "cumulative_attempt_cap": 8103,
                      "interrupted_retry_count": 3}), flush=True)


def save_case(output, row, items, answers, check, reused):
    scores, dims = [], {}
    for item in items:
        dims[item["dimension"]] = grade(answers[item["question"]["id"]])
        if len(dims) == len(DIMENSIONS):
            scores.append(ScoredInterval(Interval(**item["interval"]), dims))
            dims = {}
    dense = dense_export(scores, row["duration"], row["grid_seconds"])
    write_json(output / "l1.json", [s.as_dict() for s in scores])
    write_json(output / "dense.json", dense)
    write_json(output / "cache_validation.json", check)
    write_json(output / "complete.json", {"status": "complete", "key": row["key"], "windows": len(scores),
        "scores": len(dense), "all_unknown_windows": sum(x.score is None for x in scores),
        "reused_formal_predictions": reused, "files": {n: file_digest(output / n) for n in
                                    ("l1.json", "dense.json", "cache_validation.json")}})


def worker(root, index):
    spec, reuse = read(root / "scope.json"), read(root / "reuse.json")
    uuid = read(root / "launch.json")["gpu_uuids"][index]
    if os.environ.get("CUDA_VISIBLE_DEVICES") != uuid:
        raise RuntimeError("Use the bounded continuation launcher")
    shard = root / f"shard_{index}"
    shard.mkdir(exist_ok=False)
    write_json(shard / "started.json", {"pid": os.getpid(), "time": time.time(), "gpu_uuid": uuid})
    for p, sha in read(root / "preparation.json")["source_files"].items():
        if file_digest(p) != sha:
            raise ValueError("Source changed before worker execution")
    add_vendor(spec["vendor"])
    import numpy as np
    import torch

    count = spec["max_attempts_per_shard"][index]
    ledger = Ledger(shard / "requests.jsonl", None, {"max_attempts": count,
        "max_logical_input_tokens": count * spec["context"], "max_worker_seconds": spec["max_seconds_per_worker"]})
    backend, completed, current, reused_count = None, [], None, 0
    try:
        processor = load_processor(spec["model"])
        for row in (r for r in spec["cases"] if r["shard"] == index):
            current = row["key"]
            folder, output = root / "inputs" / current, shard / current
            output.mkdir()
            items, record = read(folder / "questions.json"), read(folder / "input.json")
            old = reuse["cases"][current]
            first_q = items[0]["question"]
            baseline_check = read(Path(spec["baseline_run"]) / f"shard_{index}" / current / "cache_validation.json")
            if old["new_attempts"] == 0:
                check = read(Path(spec["previous_run"]) / f"shard_{index}" / current / "cache_validation.json")
                check.update(continuation_gate(old["formal"][first_q["id"]], old["repeat"], old["fresh"], check["cache"]))
                check["reused_from_predecessor"] = True
                answers = old["formal"]
            else:
                pixels = torch.from_numpy(np.load(folder / "pixels.npy", allow_pickle=False))
                if tensor_digest(pixels) != record["pixels_sha256"]:
                    raise ValueError("Frozen pixels changed")
                for item, contract in zip(items, read(folder / "input_contract.json"), strict=True):
                    batch = make_batch(processor, record, item["question"], spec["context"])
                    if tensor_digest(batch["input_ids"]) != contract["input_ids_sha256"]:
                        raise ValueError("Tokenizer contract changed")
                if backend is None:
                    backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                    write_json(shard / "model_load_receipt.json", backend.load_audit)
                else:
                    backend.set_video(record, pixels)
                ledger.backend = backend
                del pixels
                with torch.no_grad():
                    fresh = old["fresh"] if old["fresh"] is not None else ledger(first_q, "cache_reference_fresh")
                    answers = dict(old["formal"])
                    with backend.model.video_cache(max_tokens=spec["context"]) as stats:
                        for offset, item in enumerate(items):
                            q = item["question"]
                            if q["id"] not in answers:
                                answers[q["id"]] = ledger(q)
                            if offset % 25 == 0:
                                atomic(shard / "progress.json", {"case": current, "completed_cases": completed,
                                    "questions_this_case": offset + 1, "questions_total": len(items),
                                    "new_attempts": ledger.attempts, "reused_formal_this_case": len(old["formal"]),
                                    "time": time.time()})
                        repeated = ledger(first_q, "cache_repeat_after_other_questions")
                        check = continuation_gate(answers[first_q["id"]], repeated, fresh, stats)
                        check.update(cache=dict(stats), feature_id=backend.feature_id, prefix_sha256=backend.prefix_sha256,
                                     reused_from_predecessor=False)
            if (check["feature_id"] != baseline_check["feature_id"]
                    or check["prefix_sha256"] != baseline_check["prefix_sha256"]):
                raise ValueError("Visual features or prefix differ from the original paired L1 baseline")
            write_json(output / "cache_validation.json", check)
            if not check["cached_gate_passed"]:
                raise ValueError("Cached repeat/isolation gate failed")
            save_case(output, row, items, answers, check, len(old["formal"]))
            reused_count += len(old["formal"])
            completed.append(current)
            atomic(shard / "progress.json", {"completed_cases": completed, "new_attempts": ledger.attempts,
                                              "reused_formal": reused_count, "case": None, "time": time.time()})
        if ledger.attempts != count:
            raise ValueError("Continuation did not consume the exact frozen remaining request set")
        write_json(shard / "complete.json", {"completed_cases": completed, "attempts": ledger.attempts,
            "successes": ledger.successes, "logical_input_tokens": ledger.tokens, "reused_formal": reused_count,
            "ledger_sha256": file_digest(ledger.path), "peak_allocated_bytes": torch.cuda.max_memory_allocated()})
    except BaseException as exc:
        write_json(shard / "failure.json", {"case": current, "error": repr(exc), "traceback": traceback.format_exc(),
            "completed_cases": completed, "attempts": ledger.attempts, "logical_input_tokens": ledger.tokens,
            "automatic_retry": False})
        raise


def launch(root, uuids):
    spec = verify(root)
    for p, sha in read(root / "reuse.json")["prior_ledger_sha256"].items():
        if file_digest(p) != sha:
            raise ValueError("Predecessor ledger changed")
    if len(uuids) != 4 or len(set(uuids)) != 4:
        raise ValueError("Four distinct idle GPUs required")
    before = [gpu_status(u) for u in uuids]
    with (root / "launch.json").open("x") as f:
        json.dump({"gpu_uuids": uuids, "before": before, "time": time.time(),
                   "preparation_sha256": file_digest(root / "preparation.json")}, f, indent=2)
    processes, logs, exits, stop = {}, [], {}, None
    try:
        for i, uuid in enumerate(uuids):
            gpu_status(uuid)
            log = (root / f"shard_{i}.log").open("x")
            logs.append(log)
            env = dict(os.environ, CUDA_VISIBLE_DEVICES=uuid, OMP_NUM_THREADS="2", MKL_NUM_THREADS="2",
                       TOKENIZERS_PARALLELISM="false", FLA_INTRACARD_CP="0", PYTHONUNBUFFERED="1")
            start = time.monotonic()
            p = subprocess.Popen([sys.executable, "-m", "highlightjev.prompt_resume", "worker", "--root", str(root),
                                  "--shard", str(i)], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            processes[i] = (p, start)
    except BaseException as exc:
        stop = "launch_failed"
        write_json(root / "launch_failure.json", {"error": repr(exc), "automatic_retry": False,
                                                 "started_shards": list(processes)})
    while len(exits) != len(processes):
        for i, (p, start) in processes.items():
            if i in exits:
                continue
            code, elapsed = p.poll(), time.monotonic() - start
            if code is None and (stop is not None or elapsed >= spec["max_seconds_per_worker"]):
                stop = stop or "time_limit"
                os.killpg(p.pid, signal.SIGKILL)
                code = p.wait()
            if code is not None:
                exits[i] = {"worker_pid": p.pid, "exit_code": code, "worker_lifecycle_seconds": elapsed,
                            "gpu_uuid": uuids[i], "stop_reason": stop, "worker_starts": 1}
                write_json(root / f"exit_{i}.json", exits[i])
                if code != 0:
                    stop = stop or f"shard_{i}_failed"
        if len(exits) != len(processes):
            time.sleep(2)
    for log in logs:
        log.close()
    write_json(root / "all_workers_exited.json", {"exits": exits,
        "gpu_seconds": sum(x["worker_lifecycle_seconds"] for x in exits.values()),
        "status": "complete" if len(exits) == 4 and all(x["exit_code"] == 0 for x in exits.values()) else "stopped"})
    print(json.dumps(read(root / "all_workers_exited.json")), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("prepare", "launch", "worker"))
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--previous", type=Path)
    p.add_argument("--gpu-uuids", nargs="+")
    p.add_argument("--shard", type=int)
    args = p.parse_args()
    if args.action == "prepare":
        if args.previous is None:
            p.error("--previous required")
        prepare(args.root, args.previous)
    elif args.action == "launch":
        launch(args.root, args.gpu_uuids or [])
    else:
        worker(args.root, args.shard)
