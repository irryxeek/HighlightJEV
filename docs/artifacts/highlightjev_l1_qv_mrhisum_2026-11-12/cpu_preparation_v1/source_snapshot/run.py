"""One bounded worker, durable per-question ledger, no implicit resume/retry."""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

from .contracts import (
    DIMENSIONS,
    ScoredInterval,
    budget_select,
    dense_export,
    digest,
    file_digest,
    ranked,
    windows,
    write_json,
)
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .pipeline import PipelineConfig, run_l1, run_l2, run_l3


class BudgetExceeded(RuntimeError):
    pass


class Ledger:
    def __init__(self, path, backend, plan):
        self.path, self.backend, self.plan = Path(path), backend, plan
        self.attempts = self.tokens = 0
        self.successes = 0
        self.started = time.monotonic()
        self.answers = {}
        self.path.touch(exist_ok=False)

    def append(self, row):
        with self.path.open("a") as stream:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def __call__(self, question, phase="pipeline"):
        _, audit = self.backend.cpu_batch(question)
        if (self.attempts >= self.plan["max_attempts"]
                or self.tokens + audit["input_tokens"] > self.plan["max_logical_input_tokens"]
                or time.monotonic() - self.started > self.plan["max_worker_seconds"]):
            raise BudgetExceeded("Frozen independent run budget exhausted")
        self.attempts += 1
        self.tokens += audit["input_tokens"]  # Reserve the complete input even when forward fails.
        row = {"attempt": self.attempts, "phase": phase, "question": question,
               "question_sha256": digest(question), **audit}
        self.append(row | {"status": "started"})
        start = time.monotonic()
        try:
            p, _ = self.backend.predict(question)
        except Exception as exc:
            self.append(row | {"status": "failed", "error": repr(exc), "seconds": time.monotonic() - start})
            raise
        self.successes += 1
        self.append(row | {"status": "complete", "probabilities": list(p), "seconds": time.monotonic() - start})
        if phase == "pipeline":
            self.answers[question["id"]] = p
        return p


def verify_freeze(root, plan):
    for path, sha in plan["source_files"].items():
        if file_digest(path) != sha:
            raise ValueError(f"Source changed since CPU freeze: {path}")
    for name, key in (("input.json", "input_sha256"), ("pixels.npy", "pixels_file_sha256")):
        if file_digest(root / name) != plan[key]:
            raise ValueError(f"Frozen input changed: {name}")
    manifest = json.loads((root / "model_manifest.json").read_text())
    if digest(manifest) != plan["model_manifest_sha256"]:
        raise ValueError("Model manifest changed")
    for name, sha in manifest.items():
        if file_digest(Path(plan["model"]) / name) != sha:
            raise ValueError(f"Model file changed: {name}")
    if not plan["execution_authorized"] or plan["max_worker_starts"] != 1 or plan["max_retries"] != 0:
        raise ValueError("Expected a reviewed, authorized one-worker zero-retry protocol")
    add_vendor(plan["vendor"])


def save_partial(root, record, config, ledger):
    from .contracts import grade

    items = []
    for interval in windows(record["sampled_duration"], config.window_seconds):
        dims = {}
        for d in DIMENSIONS:
            p = ledger.answers.get(f"L1:{interval.id}:{d}") if ledger is not None else None
            if p is not None:
                dims[d] = grade(p)
        items.append(ScoredInterval(interval, dims, "complete" if len(dims) == 5 else "incomplete"))
    write_json(root / "l1_partial.json", [x.as_dict() for x in items])
    write_json(root / "l1_partial_dense.json", dense_export(items, record["sampled_duration"]))


def worker(root):
    # Parent verified all files before creating the one worker. Also verify code here.
    start_record = json.loads((root / "worker_started.json").read_text())
    if os.environ.get("CUDA_VISIBLE_DEVICES") != start_record["gpu"]["selected_uuid"]:
        raise RuntimeError("Worker must be launched by the bounded parent")
    with (root / "worker_entered.json").open("x") as stream:
        json.dump({"pid": os.getpid(), "started_unix": time.time()}, stream)
    import numpy as np
    import torch

    plan = json.loads((root / "protocol.json").read_text())
    for path, sha in plan["source_files"].items():
        if file_digest(path) != sha:
            raise ValueError("Source changed between parent check and worker startup")
    add_vendor(plan["vendor"])
    record = json.loads((root / "input.json").read_text())
    config = PipelineConfig(**plan["pipeline"])
    ledger = None
    try:
        processor = load_processor(plan["model"])
        pixels = torch.from_numpy(np.load(root / "pixels.npy", allow_pickle=False))
        if tensor_digest(pixels) != record["pixels_sha256"]:
            raise ValueError("Processed pixel content hash differs")
        questions = json.loads((root / "l1_questions.json").read_text())
        expected = json.loads((root / "l1_input_contract.json").read_text())
        for q, audit in zip(questions, expected, strict=True):
            batch = make_batch(processor, record, q, plan["context"])
            if tensor_digest(batch["input_ids"]) != audit["input_ids_sha256"]:
                raise ValueError("CPU tokenizer contract changed before inference")
        backend = OfficialCachedBackend(plan["model"], processor, record, pixels, plan["context"])
        del pixels
        write_json(root / "model_load_receipt.json", backend.load_audit | {
            "feature_sha256": backend.feature_sha256, "feature_id": backend.feature_id,
            "cuda_device": torch.cuda.get_device_name(0)})
        ledger = Ledger(root / "requests.jsonl", backend, plan)
        with torch.no_grad():
            # Same executor/weights, no active cache: a complete causal forward reference.
            fresh = ledger(questions[0], phase="cache_reference_fresh")
            with backend.model.video_cache(max_tokens=plan["context"]) as stats:
                l1 = run_l1(ledger, record["sampled_duration"], config)
                write_json(root / "l1.json", [x.as_dict() for x in l1])
                write_json(root / "l1_dense.json", dense_export(l1, record["sampled_duration"]))
                repeated = ledger(questions[0], phase="cache_repeat_after_other_questions")
                first = ledger.answers[questions[0]["id"]]
                repeat_error = max(abs(a - b) for a, b in zip(first, repeated, strict=True))
                fresh_error = max(abs(a - b) for a, b in zip(first, fresh, strict=True))
                cache_ok = repeat_error <= 1e-5 and fresh_error <= 0.01 and stats["misses"] == 1
                write_json(root / "cache_validation.json", {"passed": cache_ok,
                    "repeat_max_abs_error": repeat_error, "fresh_max_abs_error": fresh_error,
                    "prefix_sha256": backend.prefix_sha256, "stats_at_l1": dict(stats)})
                if not cache_ok:
                    raise ValueError("Cached isolation/equivalence gate failed; L2/L3 are not run")
                orders = {"L1": ranked(l1)}
                if plan["level"] >= 2:
                    l2, merges, selected = run_l2(ledger, l1, config)
                    orders["L2"] = l2
                    write_json(root / "l2.json", {"candidate_ids": selected, "merge_decisions": merges,
                                                  "events": [x.as_dict() for x in l2]})
                if plan["level"] >= 3:
                    l3, comparisons = run_l3(ledger, orders["L2"], config, plan["budget_seconds"])
                    orders["L3"] = l3
                    write_json(root / "l3.json", {"comparisons": comparisons,
                                                  "order": [x.interval.id for x in l3]})
                children = {x.interval.id: x for x in l1}
                write_json(root / "selections.json", {k: budget_select(v, plan["budget_seconds"], children)
                                                        for k, v in orders.items()})
            write_json(root / "cache_stats.json", backend.model.last_video_cache_stats)
        scores = [x.score for x in l1 if x.score is not None]
        write_json(root / "complete.json", {"status": "functional_complete", "level": plan["level"],
            "attempts": ledger.attempts, "successes": ledger.successes, "retries": 0,
            "logical_input_tokens": ledger.tokens, "generated_tokens": 0,
            "l1_windows": len(l1), "all_dimensions_unknown_windows": sum(x.score is None for x in l1),
            "known_score_range": [min(scores), max(scores)] if scores else None,
            "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
            "peak_reserved_bytes": torch.cuda.max_memory_reserved(),
            "benchmark_accuracy_measured": False})
    except BaseException as exc:
        save_partial(root, record, config, ledger)
        write_json(root / "failure.json", {"error": repr(exc), "traceback": traceback.format_exc(),
            "attempts": ledger.attempts if ledger else 0, "successes": ledger.successes if ledger else 0,
            "logical_input_tokens": ledger.tokens if ledger else 0, "automatic_retry": False})
        raise


def gpu_status(uuid):
    raw = subprocess.check_output(["nvidia-smi", "--query-gpu=uuid,memory.used,utilization.gpu",
                                   "--format=csv,noheader,nounits"], text=True)
    processes = subprocess.check_output(["nvidia-smi", "--query-compute-apps=gpu_uuid,pid",
                                         "--format=csv,noheader,nounits"], text=True)
    match = [line.split(",") for line in raw.splitlines() if line.split(",")[0].strip() == uuid]
    if len(match) != 1 or int(match[0][1]) >= 512 or int(match[0][2]) >= 5:
        raise RuntimeError("Selected GPU is not idle")
    if any(line.split(",")[0].strip() == uuid for line in processes.splitlines()):
        raise RuntimeError("Selected GPU already has a compute process")
    return {"query": raw, "compute_processes": processes, "selected_uuid": uuid}


def launch(root, uuid):
    plan = json.loads((root / "protocol.json").read_text())
    verify_freeze(root, plan)
    before = gpu_status(uuid)
    # O_EXCL creates an immutable one-start guard. Failed starts are also retained.
    with (root / "worker_started.json").open("x") as stream:
        json.dump({"pid": os.getpid(), "started_unix": time.time(), "gpu": before,
                   "protocol_sha256": file_digest(root / "protocol.json")}, stream, indent=2)
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=uuid, OMP_NUM_THREADS="2", MKL_NUM_THREADS="2",
               FLA_INTRACARD_CP="0", PYTHONUNBUFFERED="1", TOKENIZERS_PARALLELISM="false")
    start = time.monotonic()
    timed_out = False
    with (root / "worker.log").open("x") as log:
        process = subprocess.Popen([sys.executable, "-m", "highlightjev.run", "--prepared", str(root),
                                    "--worker"], env=env, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            code = process.wait(timeout=plan["max_worker_seconds"])
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)  # Only this newly owned process group.
            code = process.wait()
    write_json(root / "exit_receipt.json", {"worker_pid": process.pid, "exit_code": code,
        "worker_lifecycle_seconds": time.monotonic() - start, "gpu_count": 1,
        "gpu_uuid": uuid, "timed_out": timed_out, "worker_starts": 1,
        "model_request_ledger_sha256": file_digest(root / "requests.jsonl")
        if (root / "requests.jsonl").exists() else None})
    if code != 0 and not (root / "failure.json").exists():
        # A killed worker cannot execute its exception handler. Preserve the same
        # full-window denominator from completed durable ledger rows in the parent.
        from types import SimpleNamespace

        rows = ([json.loads(line) for line in (root / "requests.jsonl").read_text().splitlines()]
                if (root / "requests.jsonl").exists() else [])
        answers = {r["question"]["id"]: r["probabilities"] for r in rows
                   if r["status"] == "complete" and r["phase"] == "pipeline"}
        save_partial(root, json.loads((root / "input.json").read_text()),
                     PipelineConfig(**plan["pipeline"]), SimpleNamespace(answers=answers))
        write_json(root / "failure.json", {"error": "worker_timeout" if timed_out else "worker_exit",
            "exit_code": code, "attempts": sum(r["status"] == "started" for r in rows),
            "logical_input_tokens": sum(r["input_tokens"] for r in rows if r["status"] == "started"),
            "automatic_retry": False})
    print(json.dumps({"output": str(root), "exit_code": code, "timed_out": timed_out}))
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", required=True)
    parser.add_argument("--gpu-uuid")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = Path(args.prepared).resolve()
    if args.worker:
        worker(root)
    else:
        if not args.gpu_uuid:
            parser.error("--gpu-uuid is required")
        sys.exit(launch(root, args.gpu_uuid))


if __name__ == "__main__":
    main()
