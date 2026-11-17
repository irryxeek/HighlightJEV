"""Bounded native-TG QV20 pilot, paired with frozen original-L1 pixels and scores."""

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
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive


def grounding_question(row):
    return {"id": row["key"] + ":TG:original_query", "task": "grounding", "query": row["query_condition"]}


def independent_probabilities(values, count):
    """TG uses independent sigmoid values, not a seven-choice distribution."""
    out = [float(x) for x in values]
    if count < 1 or len(out) != count or not all(math.isfinite(x) and 0 <= x <= 1 for x in out):
        raise ValueError("Invalid native TG sigmoid output")
    return out


def project_curve(values, bounds, duration, step=2.):
    """Project native pair cells to QV IDs, weighting only real temporal support."""
    if not all(math.isfinite(x) and x > 0 for x in (duration, step)):
        raise ValueError("Positive finite duration and grid step required")
    values = independent_probabilities(values, len(bounds))
    cursor = 0.
    for start, end in bounds:
        if not all(math.isfinite(x) for x in (start, end)) or start != cursor or end <= start:
            raise ValueError("TG temporal cells must be finite, contiguous and start at zero")
        cursor = end
    if cursor > duration + 1e-8 or math.ceil(cursor / step) != math.ceil(duration / step):
        raise ValueError("Cannot invent a missing native QV cell")
    result = []
    for i in range(math.ceil(duration / step)):
        start, end = i * step, min(duration, (i + 1) * step)
        overlaps = [max(0., min(end, b) - max(start, a)) for a, b in bounds]
        support = sum(overlaps)
        if support <= 0:
            raise ValueError("An evaluation cell has no real visual support")
        result.append({"start": start, "end": end,
            "score": sum(p * weight for p, weight in zip(values, overlaps, strict=True)) / support,
            "observed_fraction": support / (end - start), "unknown_fraction": 0., "failure_fraction": 0.})
    return result


def cache_check(first, repeated, fresh, stats):
    if not first or len(first) != len(repeated) or len(first) != len(fresh):
        raise ValueError("TG cache checks require complete matched vectors")
    error = max(abs(a - b) for a, b in zip(first, repeated, strict=True))
    return {"cached_gate_passed": error <= 1e-5 and stats["misses"] == 1 and stats["queries"] == 2,
        "repeat_max_abs_error": error,
        "fresh_max_abs_error": max(abs(a - b) for a, b in zip(first, fresh, strict=True)),
        "fresh_threshold_025_flips": sum((a >= .25) != (b >= .25) for a, b in zip(first, fresh, strict=True)),
        "cross_path_equivalence_claimed": False, "unknown_option": "not defined for native TG"}


def prepare_one(root, row):
    from .dataset_input import prepare_case

    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    root = Path(root)
    spec = read(root / "scope.json")
    start = time.monotonic()
    receipt = prepare_case(root, row["key"])
    folder = root / "inputs" / row["key"]
    previous = Path(spec["baseline_root"]) / "inputs" / row["key"]
    old = read(previous / "cpu_complete.json")
    if receipt["files"] != old["files"]:
        raise ValueError("Reconstructed inputs do not exactly match the previous L1 pixels/PTS/questions")
    record = read(folder / "input.json")
    processor = load_processor(spec["model"])
    question = grounding_question(row)
    batch = make_batch(processor, record, question, spec["context"])
    count = record["grid_thw"][0]
    if batch["decision_tasks"].tolist() != [0] or batch["score_mask"].sum().item() != count:
        raise ValueError("TG must score every native timestamp using task=grounding")
    contract = {"input_ids_sha256": tensor_digest(batch["input_ids"]),
        "input_tokens": batch["input_ids"].numel(), "candidate_count": count,
        "score_mask_sha256": tensor_digest(batch["score_mask"]),
        "query": question, "old_L1_inputs_byte_identical": True,
        "cpu_prepare_seconds": time.monotonic() - start, "new_model_calls": 0, "cuda_initialized": False}
    write_json(folder / "tg_contract.json", contract)
    return {"key": row["key"], **contract}


def prepare(root, baseline):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preparation required")
    root.mkdir(parents=True, exist_ok=False)
    old = read(baseline / "scope.json")
    rows = [r for r in old["cases"] if r["dataset"] == "qv"][:20]
    if len(rows) != 20 or len({r["key"] for r in rows}) != 20:
        raise ValueError("Expected the fixed first twenty QV entries")
    fields = ("model", "model_manifest_sha256", "model_revision", "vendor", "upstream_commit", "fps",
              "max_frames", "visual_tokens", "context", "window_seconds", "max_pts_drift_seconds")
    repair = "/ssd/linyifei/highlightjev/runs/l1_qv_tail_repair26_20261113_v1"
    spec = {k: old[k] for k in fields} | {"cases": rows, "baseline_root": str(baseline),
        "version": "native_TG_qv20_fixed_L1_pixels_20261113_v1", "client_date": "2026-11-13",
        "authorization": "User requested checking idle cards and a small TG test", "execution_authorized": True,
        "selection": "First twenty QV entries in original frozen pre-inference scope; no metrics/GT selection",
        "dataset_previously_viewed": True, "formal_TG_questions": 20, "cache_diagnostic_questions": 40,
        "max_attempts": 60, "max_logical_input_tokens": 60 * old["context"], "generated_tokens": 0,
        "max_worker_seconds": 1200, "max_gpu_seconds": 1200, "max_worker_starts": 1,
        "max_concurrent_gpus": 1, "max_retries": 0, "max_queue_seconds": 7200,
        "min_free_disk_bytes": 50 * 1024**3, "priority_repair_root": repair,
        "budget_owner": "Independent user-authorized native TG pilot; no existing quotas reset or transferred",
        "decoder": read(Path(old["model"]) / "config.json")["decoder"],
        "sampling_limit": "Same 2fps/cap512 as L1, not the official 4fps TG benchmark recipe",
        "label_policy": "Read labels only after this independent TG worker exits; no tuning or retries"}
    write_json(root / "scope.json", spec)
    frozen = {}
    for row in rows:
        folder = baseline / "cases" / row["key"]
        receipt = read(folder / "complete.json")
        for path in (folder / "complete.json", baseline / "inputs" / row["key"] / "cpu_complete.json"):
            frozen[str(path)] = file_digest(path)
        for name, sha in receipt["files"].items():
            if file_digest(folder / name) != sha:
                raise ValueError("Previous completed L1 prediction changed")
            frozen[str(folder / name)] = sha
    write_json(root / "prior_predictions.json", {"files": frozen, "existing_model_results_rerun": 0})
    for name in ("model_manifest.json", "evaluation_binding.json"):
        shutil.copy2(baseline / name, root / name)
    # Read immutable drained ledgers, not the growing continuation ledger.
    handoff = read(baseline / "handoff.json")
    timing = {r["key"]: {"formal_calls": 0, "formal_seconds": 0., "diagnostic_calls": 0,
                         "diagnostic_seconds": 0.} for r in rows}
    ledger_hashes = {}
    for index in range(4):
        ledger = Path(handoff["previous"]) / f"shard_{index}/requests.jsonl"
        if file_digest(ledger) != handoff["shards"][str(index)]["ledger_sha256"]:
            raise ValueError("Drained historical QA ledger changed")
        ledger_hashes[str(ledger)] = file_digest(ledger)
        with ledger.open() as stream:
            for line in stream:
                event = json.loads(line)
                key = event.get("question", {}).get("id", "").split(":", 1)[0]
                if key in timing and event["status"] == "complete":
                    group = "formal" if event["phase"] == "pipeline" else "diagnostic"
                    timing[key][group + "_calls"] += 1
                    timing[key][group + "_seconds"] += event["seconds"]
    for row in rows:
        if timing[row["key"]]["formal_calls"] != row["formal_questions"]:
            raise ValueError("Incomplete frozen timing reference")
    write_json(root / "qa_timing_reference.json", {"per_case": timing, "ledger_hashes": ledger_hashes,
        "limit": "Historical per-call scoring time, includes CPU input construction; different execution time/load, not end-to-end controlled timing"})
    if shutil.disk_usage(root).free < spec["min_free_disk_bytes"] + 12 * 1024**3:
        raise RuntimeError("Insufficient CPU scratch space")
    with concurrent.futures.ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn")) as pool:
        receipts = list(pool.map(prepare_one, [str(root)] * len(rows), rows))
    write_json(root / "cpu_preparation.json", {"cases": receipts, "prepared": len(receipts),
        "exact_input_tokens_if_complete": 3 * sum(r["input_tokens"] for r in receipts),
        "max_input_tokens": max(r["input_tokens"] for r in receipts), "new_model_calls": 0, "gpu_allocations": 0})
    print(json.dumps({"prepared": len(receipts), "calls_planned": 60}), flush=True)


def verify_prior(root):
    for path, sha in read(root / "prior_predictions.json")["files"].items():
        if file_digest(path) != sha:
            raise ValueError("Old L1 inputs or successful predictions changed")


def freeze(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Freeze is CPU-only")
    spec = read(root / "scope.json")
    verify_prior(root)
    for name, sha in read(root / "model_manifest.json").items():
        if file_digest(Path(spec["model"]) / name) != sha:
            raise ValueError("Model weights changed")
    original = Path(spec["baseline_root"]) / "source_snapshot/highlightjev"
    for name in ("official.py", "contracts.py", "dataset_input.py", "prompts.py", "run.py"):
        if file_digest(original / name) != file_digest(Path(__file__).parent / name):
            raise ValueError("Paired original backend or sampling source changed")
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, target / p.name)
    files = {p.name: file_digest(p) for p in root.glob("*.json")}
    files.update({str(p.relative_to(root)): file_digest(p) for p in (root / "inputs").rglob("*.json")})
    write_json(root / "preparation.json", {"files": files,
        "sources": {str(p.relative_to(root)): file_digest(p) for p in target.glob("*.py")},
        "new_model_calls": 0, "gpu_allocations": 0})


def verify(root):
    for group in ("files", "sources"):
        for name, sha in read(root / "preparation.json")[group].items():
            if file_digest(root / name) != sha:
                raise ValueError("Frozen TG protocol/source/input changed: " + name)
    verify_prior(root)
    spec = read(root / "scope.json")
    if not spec["execution_authorized"] or spec["max_retries"] != 0 or spec["max_worker_starts"] != 1:
        raise ValueError("Unexpected TG authorization or retry scope")
    add_vendor(spec["vendor"])
    return spec


class TGBackend(OfficialCachedBackend):
    """Reuse official weights/cache; retain native independent sigmoid semantics."""

    def predict(self, question):
        batch, info = self.cpu_batch(question)
        if self.features._version != self.feature_version:
            raise ValueError("Frozen visual features changed")
        batch = {k: v.to(self.device) if isinstance(v, self.torch.Tensor) else v for k, v in batch.items()}
        with self.torch.no_grad():
            result = self.model(**batch, visual_features=self.features, feature_cache_ids=[self.feature_id])
        self.torch.cuda.synchronize()
        logits = result["logits"][0].float().cpu().tolist()
        values = independent_probabilities(result["probabilities"][0].float().cpu().tolist(), self.record["grid_thw"][0])
        if len(logits) != len(values) or not all(math.isfinite(x) for x in logits):
            raise ValueError("Nonfinite or incomplete TG logits")
        self.last_logits = logits
        return values, info


def worker(root):
    from .full_l1 import release_new_pixels
    from .run import Ledger

    spec = verify(root)
    if os.environ.get("CUDA_VISIBLE_DEVICES") != read(root / "launch.json")["gpu_uuid"]:
        raise RuntimeError("Use the bounded TG launcher")
    directory = root / "worker"
    directory.mkdir(exist_ok=False)
    write_json(directory / "started.json", {"pid": os.getpid(), "time": time.time()})
    import numpy as np
    import torch
    from videojev_hf.videojev_temporal import decode

    ledger = Ledger(directory / "requests.jsonl", None, spec)
    backend, complete, current = None, [], None
    try:
        processor = load_processor(spec["model"])
        for row in spec["cases"]:
            current = row["key"]
            folder, output = root / "inputs" / current, root / "cases" / current
            output.mkdir(parents=True, exist_ok=False)
            atomic(directory / "progress.json", {"case": current, "phase": "loading", "complete": len(complete),
                "attempts": ledger.attempts, "time": time.time()})
            record, contract = read(folder / "input.json"), read(folder / "tg_contract.json")
            pixel_path = folder / "pixels.npy"
            if file_digest(pixel_path) != read(folder / "cpu_complete.json")["files"]["pixels.npy"]:
                raise ValueError("Original paired pixels changed")
            pixels = torch.from_numpy(np.load(pixel_path, allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Paired pixel tensor changed")
            first_video = backend is None
            load_start = time.monotonic()
            if first_video:
                backend = TGBackend(spec["model"], processor, record, pixels, spec["context"])
                write_json(directory / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            torch.cuda.synchronize()
            preparation_seconds = time.monotonic() - load_start
            del pixels
            ledger.backend = backend
            question = grounding_question(row)
            batch, info = backend.cpu_batch(question)
            if (tensor_digest(batch["input_ids"]) != contract["input_ids_sha256"]
                    or info["input_tokens"] != contract["input_tokens"]):
                raise ValueError("TG question differs from frozen CPU contract")
            with torch.no_grad():
                fresh = ledger(question, "cache_reference_fresh")
                with backend.model.video_cache(max_tokens=spec["context"]) as stats:
                    start = time.monotonic()
                    first = ledger(question, "pipeline")
                    formal_seconds = time.monotonic() - start
                    logits = list(backend.last_logits)
                    write_json(output / "formal_raw.json", {"question": question, "logits": logits,
                        "probabilities": first, "cache_gate_not_yet_checked": True})
                    repeated = ledger(question, "cache_repeat_same_query")
                    check = cache_check(first, repeated, fresh, stats)
                    check.update(cache=dict(stats), prefix_sha256=backend.prefix_sha256, feature_id=backend.feature_id)
                write_json(output / "cache_validation.json", check)
                if not check["cached_gate_passed"]:
                    raise ValueError("Native TG Cached repeat/cache-miss gate failed")
            interval, raw = decode(logits, record["score_times"], record["sampled_duration"],
                spec["decoder"]["threshold"], spec["decoder"]["smooth"], bounds=record["score_bounds"],
                postprocess=spec["decoder"]["postprocess"], return_raw=True)
            result = {"key": current, "question": question, "logits": logits, "probabilities": first,
                "interval": interval, "raw_interval": raw, "times": record["score_times"],
                "bounds": record["score_bounds"], "decoder": spec["decoder"],
                "all_below_threshold": all(p < spec["decoder"]["threshold"] for p in first),
                "native_decoder_requires_one_interval_even_when_all_negative": True,
                "formal_seconds_including_ledger": formal_seconds,
                "model_load_and_first_encoding_seconds" if first_video else "video_encoding_seconds": preparation_seconds}
            write_json(output / "prediction.json", result)
            write_json(output / "dense.json", project_curve(first, record["score_bounds"], row["duration"]))
            write_json(output / "complete.json", {"status": "complete", "key": current, "formal_calls": 1,
                "cache_diagnostic_calls": 2, "files": {n: file_digest(output / n) for n in
                    ("prediction.json", "dense.json", "cache_validation.json", "formal_raw.json")}})
            release_new_pixels(root, current)
            complete.append(current)
            ledger.answers.clear()
        if (ledger.attempts != 60 or ledger.successes != 60
                or ledger.tokens != read(root / "cpu_preparation.json")["exact_input_tokens_if_complete"]):
            raise ValueError("TG request/token accounting mismatch")
        verify_prior(root)
        write_json(directory / "complete.json", {"completed_cases": complete, "attempts": ledger.attempts,
            "successes": ledger.successes, "logical_input_tokens": ledger.tokens,
            "ledger_sha256": file_digest(ledger.path), "peak_allocated_bytes": torch.cuda.max_memory_allocated()})
    except BaseException as exc:
        write_json(directory / "failure.json", {"case": current, "error": repr(exc), "traceback": traceback.format_exc(),
            "completed_cases": complete, "attempts": ledger.attempts, "logical_input_tokens": ledger.tokens,
            "automatic_retry": False})
        raise


def priority_exclusion(repair):
    """Let the existing repair claim its first GPU; never race it for that device."""
    repair = Path(repair)
    if (repair / "worker_exit.json").exists() and read(repair / "worker_exit.json")["status"] in ("complete", "failed"):
        return set()
    if (repair / "launch.json").exists():
        return {read(repair / "launch.json")["gpu_uuid"]}
    state = read(repair / "status.json").get("phase")
    if state in ("queue_expired", "failed", "complete"):
        return set()
    return None


def queue(root):
    from .run import gpu_status

    spec = verify(root)
    with (root / "queue_started.json").open("x") as stream:
        json.dump({"pid": os.getpid(), "time": time.time(), "worker_starts_allowed": 1}, stream)
    deadline, selected = time.monotonic() + spec["max_queue_seconds"], None
    while time.monotonic() < deadline and selected is None:
        excluded = priority_exclusion(spec["priority_repair_root"])
        if excluded is not None:
            devices = subprocess.check_output(["nvidia-smi", "--query-gpu=uuid", "--format=csv,noheader"], text=True)
            for uuid in devices.splitlines():
                if uuid in excluded:
                    continue
                try:
                    gpu_status(uuid)
                    time.sleep(2)
                    gpu_status(uuid)
                except RuntimeError:
                    continue
                selected = uuid
                break
        if selected is None:
            atomic(root / "status.json", {"phase": "waiting_for_repair_priority" if excluded is None else "waiting_for_idle_gpu",
                "time": time.time(), "new_model_calls": 0, "prepared_cases": 20})
            time.sleep(20)
    if selected is None:
        atomic(root / "status.json", {"phase": "queue_expired", "worker_starts": 0, "time": time.time()})
        return
    verify(root)
    for name, sha in read(root / "model_manifest.json").items():
        if file_digest(Path(spec["model"]) / name) != sha:
            raise ValueError("Model changed after freeze")
    before = gpu_status(selected)
    with (root / "launch.json").open("x") as stream:
        json.dump({"gpu_uuid": selected, "before": before, "time": time.time(),
                   "preparation_sha256": file_digest(root / "preparation.json")}, stream)
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=selected, PYTHONPATH=str(root / "source_snapshot"),
        OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", TOKENIZERS_PARALLELISM="false", FLA_INTRACARD_CP="0", PYTHONUNBUFFERED="1")
    start = time.monotonic()
    with (root / "worker.log").open("x") as log:
        child = subprocess.Popen([sys.executable, "-m", "highlightjev.tg_pilot", "worker", "--root", str(root)],
            env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        stop = None
        try:
            while child.poll() is None:
                elapsed = time.monotonic() - start
                if elapsed >= spec["max_worker_seconds"] - 5:
                    stop = "GPU lifecycle cap"
                elif shutil.disk_usage(root).free < spec["min_free_disk_bytes"]:
                    stop = "Disk floor reached"
                if stop:
                    os.killpg(child.pid, signal.SIGKILL)
                    break
                progress = root / "worker/progress.json"
                atomic(root / "status.json", {"phase": "running", "gpu_uuid": selected, "worker_pid": child.pid,
                    "gpu_seconds": elapsed, "progress": read(progress) if progress.exists() else None, "time": time.time()})
                time.sleep(5)
        except BaseException:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()
            raise
        code = child.wait()
    write_json(root / "worker_exit.json", {"worker_pid": child.pid, "exit_code": code,
        "status": "complete" if code == 0 and (root / "worker/complete.json").exists() else "failed",
        "gpu_seconds": time.monotonic() - start, "stop_reason": stop, "worker_starts": 1, "retries": 0})
    with (root / "evaluation.log").open("x") as log:
        result = subprocess.run(["/ssd/linyifei/longvt-repro/env/inference/bin/python", "-m", "highlightjev.tg_pilot",
            "evaluate", "--root", str(root)], env=dict(env, CUDA_VISIBLE_DEVICES="", OPENBLAS_NUM_THREADS="2"),
            stdout=log, stderr=subprocess.STDOUT, timeout=900)
    atomic(root / "status.json", {"phase": "complete" if code == 0 and result.returncode == 0 else "incomplete",
        "worker_exit_code": code, "evaluation_exit_code": result.returncode, "time": time.time()})


def evaluate(root):
    import numpy as np

    from .evaluate_l1 import validate_dense

    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only evaluation required")
    spec, exits = verify(root), read(root / "worker_exit.json")
    if worker_is_alive(root, exits):
        raise ValueError("TG worker must exit before evaluation")
    binding = read(root / "evaluation_binding.json")
    predictions, frozen = {}, {}
    for row in spec["cases"]:
        folder = root / "cases" / row["key"]
        if (folder / "complete.json").exists():
            for name, sha in read(folder / "complete.json")["files"].items():
                if file_digest(folder / name) != sha:
                    raise ValueError("Completed TG prediction changed")
                frozen[str(folder / name)] = sha
            predictions[row["key"]] = {"scores": validate_dense(read(folder / "dense.json"), row["duration"], 2),
                                        "prediction": read(folder / "prediction.json")}
        else:
            predictions[row["key"]] = None
    write_json(root / "prediction_freeze.json", {"files": frozen, "label_free_before_this_evaluation": True,
        "failed_or_unattempted_cases": [k for k, v in predictions.items() if v is None], "full_denominator": 20})
    for path, sha in binding["files_sha256"].items():
        if str(path).startswith(binding["qv_official_source"]):
            if file_digest(path) != sha:
                raise ValueError("QV evaluation binding changed")
    if file_digest(binding["qv_labels"]) != binding["qv_labels_sha256"]:
        raise ValueError("QV labels changed")
    sys.path.insert(0, binding["qv_official_source"])
    from standalone_eval import eval as qv
    from videojev_hf.videojev_temporal import interval_iou

    labels = {str(r["qid"]): r for r in (json.loads(line) for line in Path(binding["qv_labels"]).read_text().splitlines())}
    per_case, ious = {}, []
    for row in spec["cases"]:
        label, key = labels[str(row["qid"])], row["key"]
        if any(row[k] != label[k] for k in ("vid", "query", "duration")):
            raise ValueError("QV label identity mismatch")
        truth = qv.mk_gt_scores(label) >= 4
        baseline_path = Path(row["historical_prediction"])
        if file_digest(baseline_path) != binding["files_sha256"][str(baseline_path)]:
            raise ValueError("Historical REZE prediction changed")
        qa = validate_dense(read(Path(spec["baseline_root"]) / "cases" / key / "dense.json"), row["duration"], 2)
        reze = read(baseline_path)["prediction"]["pred_saliency_scores"]
        tg = predictions[key]
        item = {}
        for arm, values in (("TG_4B", tg["scores"] if tg else None), ("L1_QA_4B", qa), ("REZE_8B", reze)):
            if values is None:
                item[arm] = {"VeryGood_mAP": 0., "VeryGood_Hit1": 0.}
                continue
            if len(values) != len(truth) or not np.isfinite(values).all():
                raise ValueError("Incomplete HD timeline")
            aps = [qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(values)))[2] for j in range(3)]
            item[arm] = {"VeryGood_mAP": 100 * float(np.mean(aps)),
                         "VeryGood_Hit1": 100 * float(truth[int(np.argmax(values))].max())}
        iou = max(interval_iou(tg["prediction"]["interval"], span) for span in label["relevant_windows"]) if tg else 0.
        ious.append(iou)
        per_case[key] = {"hd": item, "TG_best_GT_IoU": iou, "TG_interval": tg["prediction"]["interval"] if tg else None}
    hd = {arm: {metric: float(np.mean([r["hd"][arm][metric] for r in per_case.values()]))
                for metric in ("VeryGood_mAP", "VeryGood_Hit1")} for arm in ("TG_4B", "L1_QA_4B", "REZE_8B")}
    grounding = {"mIoU": 100 * float(np.mean(ious)),
                 **{f"R1@{t}": 100 * float(np.mean(np.asarray(ious) >= t)) for t in (.3, .5, .7)}}
    official_r1_checked = []
    for row in spec["cases"]:
        tg = predictions[row["key"]]
        if tg:
            label = labels[str(row["qid"])]
            official = qv.compute_mr_r1([{"qid": row["qid"], "pred_relevant_windows": [tg["prediction"]["interval"] + [1.]]}],
                                        [label], iou_thds=np.asarray([.3, .5, .7]))
            if any(official[str(t)] != 100 * (per_case[row["key"]]["TG_best_GT_IoU"] >= t) for t in (.3, .5, .7)):
                raise ValueError("Grounding recall disagrees with official QV evaluator")
            official_r1_checked.append(row["key"])
    timing = {"phases": {}, "source_qa": read(root / "qa_timing_reference.json"), "worker": exits}
    ledger = root / "worker/requests.jsonl"
    counts, tokens = {}, 0
    if ledger.exists():
        with ledger.open() as stream:
            for line in stream:
                r = json.loads(line)
                counts[r["status"]] = counts.get(r["status"], 0) + 1
                if r["status"] == "started":
                    tokens += r["input_tokens"]
                if r["status"] == "complete":
                    phase = timing["phases"].setdefault(r["phase"], {"count": 0, "seconds": 0.})
                    phase["count"] += 1
                    phase["seconds"] += r["seconds"]
    result = {"n": 20, "completed": sum(v is not None for v in predictions.values()), "hd": hd,
        "grounding": grounding, "per_case": per_case, "timing": timing, "ledger_counts": counts,
        "logical_input_tokens": tokens, "budget_reset_or_transfer": False,
        "official_QV_R1_checked_cases": official_r1_checked,
        "limits": ["Small previously viewed validation subset, not full performance",
                   "Same L1 pixels/model, but native query grounding is a different task from five-dimensional value scoring",
                   "Historical QA timing is not a controlled end-to-end speed benchmark",
                   "2fps controlled input, not the official 4fps TG/TimeLens reproduction"]}
    write_json(root / "results.json", result)
    lines = ["# 原生 TG / QV20 小批量结果", "", f"完成 {result['completed']}/20；所有失败/未尝试保留 20 分母。", "",
        "| 方法 | VeryGood mAP | Hit@1 |", "|---|---:|---:|"]
    for arm, value in hd.items():
        lines.append(f"| {arm} | {value['VeryGood_mAP']:.4f} | {value['VeryGood_Hit1']:.4f} |")
    lines += ["", "原生 TG 定位指标（原 QV relevant_windows，单位 %）：" + json.dumps(grounding), "",
        "同 L1 像素与模型；TG 使用原 query，一次输出全片相关性。未增加五维 TG 提示或调阈值。",
        "这是 20 条小样本与 2fps 受控输入测试，不是官方 4fps/TimeLens 复现。耗时与完整原始输出见 results.json；历史 QA 耗时不是严格端到端加速消融。"]
    (root / "REPORT.md").write_text("\n".join(lines) + "\n")
    verify_prior(root)
    write_json(root / "complete.json", {"status": "complete" if result["completed"] == 20 else "partial",
        "completed": result["completed"], "results_sha256": file_digest(root / "results.json"),
        "report_sha256": file_digest(root / "REPORT.md"), "old_predictions_modified": False})
    print(json.dumps({"completed": result["completed"], "hd": hd, "grounding": grounding, "costs": counts}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "freeze", "queue", "worker", "evaluate"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--baseline-root", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.root, args.baseline_root)
    else:
        globals()[args.action](args.root)
