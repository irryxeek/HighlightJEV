"""Bounded dataset L1 pilot: four independent shards, no retries or label reads."""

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
from .dataset_input import (
    MR_PREVIOUS,
    QV_SOURCE,
    prepare_case,
    question_items,
    selected_cases,
    validate_media_tail,
)
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .prepare import source_manifest
from .run import Ledger, gpu_status


def read(path):
    return json.loads(Path(path).read_text())


def atomic(path, value):
    p = Path(path)
    temp = p.with_suffix(".tmp")
    write_json(temp, value)
    temp.replace(p)


def initialize(root):
    from .contracts import MODEL_REVISION, UPSTREAM_COMMIT

    root.mkdir(parents=True, exist_ok=False)
    model = Path("/ssd/linyifei/highlightjev/models/VideoJev-4B")
    cases = selected_cases()
    model_manifest = {p.name: file_digest(p) for p in sorted(model.iterdir()) if p.is_file()}
    write_json(root / "model_manifest.json", model_manifest)
    spec = {"version": "highlightjev_l1_qv20_mrhisum10_v2", "cases": cases,
        "selection": "existing complete QV20 train development subset and previous Mr.HiSum first10; no metric filtering",
        "selection_sources": {str(QV_SOURCE): file_digest(QV_SOURCE),
            str(MR_PREVIOUS / "rows10.json"): file_digest(MR_PREVIOUS / "rows10.json")},
        "model": str(model), "model_manifest_sha256": digest(model_manifest), "model_revision": MODEL_REVISION,
        "vendor": "/ssd/linyifei/highlightjev/vendor/VideoJev", "upstream_commit": UPSTREAM_COMMIT,
        "fps": 2.0, "max_frames": 512, "visual_tokens": 16384, "context": 24576,
        "window_seconds": 3.0, "max_pts_drift_seconds": 0.25,
        "tail_policy": "QV gap <=0.25s; Mr.HiSum ceil(decoded duration) equals annotation seconds; no synthetic tail frames",
        "qa_formal": sum(len(question_items(r)) for r in cases),
        "qa_cache_checks": 2 * len(cases), "max_worker_starts": 4, "max_concurrent_gpus": 4,
        "max_seconds_per_worker": 2700, "max_gpu_seconds_total": 10800, "retries": 0,
        "execution_authorized": True, "authorization": "User requested L1 on QVHighlights and Mr.HiSum",
        "budget_owner": "independent L1 dataset pilot; no prior allowances transferred",
        "unknown": "U wins ties; all-unknown = null; dense export sentinel -1 plus coverage masks",
        "projection": "overlap weighted target 3s windows -> native QV 2s / Mr.HiSum 1s grid",
        "dataset_metrics": {"qv": ["VeryGood mAP", "VeryGood Hit@1"],
                            "mrhisum": ["mAP50", "mAP15", "summary F1 (secondary)"]}}
    spec["max_attempts"] = spec["qa_formal"] + spec["qa_cache_checks"]
    spec["max_logical_input_tokens"] = spec["max_attempts"] * spec["context"]
    write_json(root / "scope.json", spec)
    # Keep labels away from the inference scope. Hash-only evaluation binding is separate.
    qv_labels = Path("/ssd/linyifei/longvt-repro/benchmark_sources/moment_detr/data/highlight_train_release.jsonl")
    mr_binding = read(MR_PREVIOUS / "evaluation_binding.json")
    evaluation = {"qv_labels": str(qv_labels), "qv_labels_sha256": file_digest(qv_labels),
        "qv_official_source": "/ssd/linyifei/longvt-repro/benchmark_sources/moment_detr",
        "qv_reze": "/ssd/linyifei/qvhighlights-zeroshot/reze_evidence_v1/runs/stage_a_b0",
        "qv_direct": "/home/linyifei/MERIT/comparisons/qwen_direct/pilot30_2026-10-28/per_sample.json",
        "mr_labels": str(Path(mr_binding["label_root"]) / "mr_hisum.h5"),
        "mr_labels_sha256": mr_binding["labels_sha256"]["mr_hisum.h5"],
        "mr_control": str(MR_PREVIOUS / "controls.json"),
        "mr_helpers": "/home/linyifei/MERIT/experiments/revalue_generic_highlight_mrhisum_core_v1"}
    sources = [Path(evaluation["mr_control"]), Path(evaluation["qv_direct"]), qv_labels]
    sources += list((Path(evaluation["qv_official_source"]) / "standalone_eval").glob("*.py"))
    sources += list(Path(evaluation["mr_helpers"]).glob("native_metrics_frozen.py"))
    sources += list((Path(evaluation["mr_helpers"]) / "vendor").rglob("*.py"))
    sources += [Path(evaluation["qv_reze"]) / "records" / f"{r['qid']}.json"
                for r in cases if r["dataset"] == "qv"]
    evaluation["files_sha256"] = {str(p): file_digest(p) for p in sources}
    write_json(root / "evaluation_binding.json", evaluation)
    return spec


def prepare(root, reuse_inputs_from=None):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Prepare with CUDA_VISIBLE_DEVICES='' for an explicit CPU-only process")
    spec = initialize(root)
    reused = []
    if reuse_inputs_from is not None:
        previous = read(reuse_inputs_from / "scope.json")
        for name in ("cases", "selection_sources", "fps", "max_frames", "visual_tokens", "context",
                     "window_seconds", "model_manifest_sha256", "upstream_commit"):
            if previous[name] != spec[name]:
                raise ValueError(f"CPU cache reuse changed {name}")
        for row in spec["cases"]:
            old = reuse_inputs_from / "inputs" / row["key"]
            if not (old / "cpu_complete.json").exists():
                continue
            receipt = read(old / "cpu_complete.json")
            if digest(read(old / "questions.json")) != digest(question_items(row, spec["window_seconds"])):
                raise ValueError("CPU cache questions differ from the current frozen rule")
            for name, sha in receipt["files"].items():
                if file_digest(old / name) != sha:
                    raise ValueError("CPU cache content changed")
            validate_media_tail(row["dataset"], row["duration"], read(old / "input.json")["sampled_duration"])
            new = root / "inputs" / row["key"]
            new.mkdir(parents=True)
            for p in old.iterdir():
                if p.name == "pixels.npy":
                    os.link(p, new / p.name)  # Both frozen arrays remain read-only to this workflow.
                else:
                    shutil.copy2(p, new / p.name)
            reused.append(receipt)
        write_json(root / "cpu_reuse.json", {"source": str(reuse_inputs_from), "cases": [x["key"] for x in reused],
                                           "new_model_calls": 0, "pixel_bytes_changed": False})
    context = multiprocessing.get_context("spawn")
    with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=context) as pool:
        reused_keys = {x["key"] for x in reused}
        jobs = [pool.submit(prepare_case, str(root), r["key"]) for r in spec["cases"] if r["key"] not in reused_keys]
        receipts = list(reused)
        for result in concurrent.futures.as_completed(jobs):
            receipt = result.result()
            receipts.append(receipt)
            print(json.dumps({"prepared": receipt["key"], "questions": receipt["question_count"],
                              "count": len(receipts)}, ensure_ascii=False), flush=True)
    files = {str(p.relative_to(root)): file_digest(p) for p in root.rglob("*") if p.is_file()}
    frozen = {"files": files, "source_files": source_manifest(), "prepared": len(receipts),
              "new_model_calls": 0, "gpu_allocations": 0}
    write_json(root / "preparation.json", frozen)
    snapshot = root / "source_snapshot"
    snapshot.mkdir()
    for p in frozen["source_files"]:
        shutil.copy2(p, snapshot / Path(p).name)
    print(json.dumps({"prepared": len(receipts), "requests": spec["max_attempts"],
                      "max_logical_input_tokens": spec["max_logical_input_tokens"]}), flush=True)


def verify(root):
    frozen = read(root / "preparation.json")
    for name, sha in frozen["files"].items():
        if file_digest(root / name) != sha:
            raise ValueError(f"Prepared file changed: {name}")
    for name, sha in frozen["source_files"].items():
        if file_digest(name) != sha:
            raise ValueError(f"Frozen source changed: {name}")
    spec = read(root / "scope.json")
    for name, sha in read(root / "model_manifest.json").items():
        if file_digest(Path(spec["model"]) / name) != sha:
            raise ValueError("Model checkpoint changed")
    add_vendor(spec["vendor"])
    return spec


def worker(root, index):
    start = read(root / "launch.json")
    uuid = start["gpu_uuids"][index]
    if os.environ.get("CUDA_VISIBLE_DEVICES") != uuid:
        raise RuntimeError("Use the bounded campaign launcher")
    shard = root / f"shard_{index}"
    shard.mkdir(exist_ok=False)
    write_json(shard / "started.json", {"pid": os.getpid(), "time": time.time(), "gpu_uuid": uuid})
    spec = read(root / "scope.json")
    for p, sha in read(root / "preparation.json")["source_files"].items():
        if file_digest(p) != sha:
            raise ValueError("Source changed before worker execution")
    add_vendor(spec["vendor"])
    import numpy as np
    import torch

    rows = [r for r in spec["cases"] if r["shard"] == index]
    count = sum(read(root / "inputs" / r["key"] / "cpu_complete.json")["question_count"] + 2 for r in rows)
    limits = {"max_attempts": count, "max_logical_input_tokens": count * spec["context"],
              "max_worker_seconds": spec["max_seconds_per_worker"]}
    backend, ledger, completed, current = None, None, [], None
    try:
        processor = load_processor(spec["model"])
        for row in rows:
            current = row["key"]
            folder = root / "inputs" / current
            output = shard / current
            output.mkdir()
            record = read(folder / "input.json")
            items, contracts = read(folder / "questions.json"), read(folder / "input_contract.json")
            pixels = torch.from_numpy(np.load(folder / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Frozen pixels changed")
            for item, contract in zip(items, contracts, strict=True):
                batch = make_batch(processor, record, item["question"], spec["context"])
                if tensor_digest(batch["input_ids"]) != contract["input_ids_sha256"]:
                    raise ValueError("Frozen tokenizer contract changed")
            if backend is None:
                backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                ledger = Ledger(shard / "requests.jsonl", backend, limits)
                write_json(shard / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            first_question = items[0]["question"]
            scores = []
            with torch.no_grad():
                fresh = ledger(first_question, "cache_reference_fresh")
                with backend.model.video_cache(max_tokens=spec["context"]) as stats:
                    current_window, dimensions = None, {}
                    for offset, item in enumerate(items):
                        p = ledger(item["question"])
                        current_window = Interval(**item["interval"])
                        dimensions[item["dimension"]] = grade(p)
                        if len(dimensions) == len(DIMENSIONS):
                            scores.append(ScoredInterval(current_window, dimensions))
                            dimensions = {}
                        if offset % 25 == 0:
                            atomic(shard / "progress.json", {"case": current, "completed_cases": completed,
                                "questions_this_case": offset + 1, "questions_total": len(items),
                                "attempts": ledger.attempts, "time": time.time()})
                    repeated = ledger(first_question, "cache_repeat_after_other_questions")
                    first = ledger.answers[first_question["id"]]
                    repeat_error = max(abs(a - b) for a, b in zip(first, repeated, strict=True))
                    fresh_error = max(abs(a - b) for a, b in zip(first, fresh, strict=True))
                    check = {"repeat_max_abs_error": repeat_error, "fresh_max_abs_error": fresh_error,
                             "cache": dict(stats), "feature_id": backend.feature_id,
                             "prefix_sha256": backend.prefix_sha256}
                    write_json(output / "cache_validation.json", check)
                    if repeat_error > 1e-5 or fresh_error > 0.01 or stats["misses"] != 1:
                        raise ValueError("Cache isolation/equivalence quality gate failed")
                dense = dense_export(scores, row["duration"], row["grid_seconds"])
                write_json(output / "l1.json", [x.as_dict() for x in scores])
                write_json(output / "dense.json", dense)
                write_json(output / "complete.json", {"status": "complete", "key": current,
                    "windows": len(scores), "scores": len(dense), "all_unknown_windows": sum(x.score is None for x in scores),
                    "files": {n: file_digest(output / n) for n in ("l1.json", "dense.json", "cache_validation.json")}})
                completed.append(current)
                atomic(shard / "progress.json", {"completed_cases": completed, "attempts": ledger.attempts,
                                                   "time": time.time(), "case": None})
        write_json(shard / "complete.json", {"completed_cases": completed, "attempts": ledger.attempts,
            "successes": ledger.successes, "logical_input_tokens": ledger.tokens,
            "peak_allocated_bytes": torch.cuda.max_memory_allocated(), "ledger_sha256": file_digest(ledger.path)})
    except BaseException as exc:
        write_json(shard / "failure.json", {"case": current, "error": repr(exc), "traceback": traceback.format_exc(),
            "completed_cases": completed, "attempts": ledger.attempts if ledger else 0,
            "logical_input_tokens": ledger.tokens if ledger else 0, "automatic_retry": False})
        raise


def launch(root, gpu_uuids):
    spec = verify(root)
    if len(gpu_uuids) != 4 or len(set(gpu_uuids)) != 4:
        raise ValueError("The frozen four-shard pilot requires four distinct idle GPUs")
    before = [gpu_status(uuid) for uuid in gpu_uuids]
    with (root / "launch.json").open("x") as stream:
        json.dump({"gpu_uuids": gpu_uuids, "before": before, "time": time.time(),
                   "preparation_sha256": file_digest(root / "preparation.json")}, stream, indent=2)
    processes, logs, exits = {}, [], {}
    stop = None
    try:
        for i, uuid in enumerate(gpu_uuids):
            gpu_status(uuid)
            log = (root / f"shard_{i}.log").open("x")
            logs.append(log)
            env = dict(os.environ, CUDA_VISIBLE_DEVICES=uuid, OMP_NUM_THREADS="2", MKL_NUM_THREADS="2",
                       TOKENIZERS_PARALLELISM="false", FLA_INTRACARD_CP="0", PYTHONUNBUFFERED="1")
            started = time.monotonic()
            p = subprocess.Popen([sys.executable, "-m", "highlightjev.campaign", "worker", "--root", str(root),
                                  "--shard", str(i)], stdout=log, stderr=subprocess.STDOUT, env=env,
                                 start_new_session=True)
            processes[i] = (p, started)
    except BaseException as exc:
        stop = "launch_failed"
        write_json(root / "launch_failure.json", {"error": repr(exc), "started_shards": list(processes),
                                                "automatic_retry": False})
    while len(exits) != len(processes):
        for i, (p, started) in processes.items():
            if i in exits:
                continue
            code = p.poll()
            elapsed = time.monotonic() - started
            if code is None and (stop is not None or elapsed >= spec["max_seconds_per_worker"]):
                stop = stop or "worker_time_limit"
                os.killpg(p.pid, signal.SIGKILL)
                code = p.wait()
            if code is not None:
                receipt = {"worker_pid": p.pid, "exit_code": code, "worker_lifecycle_seconds": elapsed,
                           "gpu_uuid": gpu_uuids[i], "stop_reason": stop, "worker_starts": 1}
                exits[i] = receipt
                write_json(root / f"exit_{i}.json", receipt)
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


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("prepare", "launch", "worker"))
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--gpu-uuids", nargs="+")
    p.add_argument("--shard", type=int)
    p.add_argument("--reuse-inputs-from", type=Path)
    args = p.parse_args()
    if args.action == "prepare":
        prepare(args.root, args.reuse_inputs_from)
    elif args.action == "launch":
        launch(args.root, args.gpu_uuids or [])
    else:
        worker(args.root, args.shard)


if __name__ == "__main__":
    main()
