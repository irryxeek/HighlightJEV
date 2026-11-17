"""Full fixed QV20/Mr.HiSum20 conditional Decision QA, native Cached singleton only."""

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
from .contracts import digest, file_digest, probabilities, write_json
from .decision_pilot import DESIGN, PROJECT, REFERENCE, cpu_only
from .decision_pilot import freeze as freeze_sources
from .decision_prompts import questions
from .decision_types import interpret_window, required_followups
from .official import add_vendor, load_processor, make_batch, tensor_digest

VERSION = "L1_DECISION_QV20_MR20_20261116_V1"
PILOT = Path("/ssd/linyifei/highlightjev/runs/l1_decision_conditional_p1_20261116_v1")
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_l1_decision_qv20_mr20_2026-11-16"
REPORT = PROJECT / "docs/highlightjev_l1_decision_qv20_mr20_results_2026-11-16.md"


def check_scope(rows):
    """Keep the original 20 dataset videos in each dataset, without metric-based selection."""
    if Counter(r["dataset"] for r in rows) != {"qv": 20, "mrhisum": 20}:
        raise ValueError("Exactly 20 videos per dataset required")
    if len({r["key"] for r in rows}) != 40:
        raise ValueError("Duplicate case")
    for ds in ("qv", "mrhisum"):
        own = [r for r in rows if r["dataset"] == ds]
        if len({r["vid"] for r in own}) != 20:
            raise ValueError("Duplicate dataset video")
    for r in rows:
        ws = r["windows"]
        if (not ws or ws[-1]["end_seconds"] != r["duration"]
                or r["duration"] != r["annotation_duration"]):
            raise ValueError("Complete original timeline required")
        for i, w in enumerate(ws):
            if (w["case_key"] != r["key"] or w["index"] != i
                    or w["start_seconds"] != 2 * i
                    or w["end_seconds"] != min(2 * i + 2, r["duration"])):
                raise ValueError("Incomplete or changed fixed 2-second grid")


def assign_shards(rows, count=4):
    loads = [0] * count
    for row in sorted(rows, key=lambda r: (-len(r["windows"]) * (19 if r["dataset"] == "qv" else 17), r["key"])):
        shard = min(range(count), key=lambda i: (loads[i], i))
        row["shard"] = shard
        loads[shard] += len(row["windows"]) * (19 if row["dataset"] == "qv" else 17)
    return loads


def matched_reuse(items, old_items, answers):
    """Reuse only byte-identical question dictionaries and valid original probabilities."""
    current = {i["question"]["id"]: i for i in items}
    old = {i["question"]["id"]: i for i in old_items}
    if not set(answers) <= current.keys() or not set(answers) <= old.keys():
        raise ValueError("Reused question missing from complete scope")
    for key, p in answers.items():
        if current[key] != old[key]:
            raise ValueError("Reused question changed")
        probabilities(p, len(current[key]["question"]["options"]))
    return dict(answers)


def dense_from_windows(windows, duration, step):
    """Native 2s QV / 1s Mr grid; preserve unknown separately from the -1 export sentinel."""
    import math

    if step not in (1, 2) or len(windows) != math.ceil(duration / 2):
        raise ValueError("Incomplete conditional timeline")
    result = []
    for i in range(math.ceil(duration / step)):
        start, end = i * step, min((i + 1) * step, duration)
        w = windows[int(start // 2)]
        if not w["bounds"][0] <= start < end <= w["bounds"][1]:
            raise ValueError("Invalid native-grid projection")
        value = w["fusion"]
        if value is not None and (not math.isfinite(value) or not 0 <= value <= 4):
            raise ValueError("Invalid 0--4 score")
        result.append({"start": start, "end": end, "score": -1.0 if value is None else value,
                       "unknown_fraction": float(value is None), "failure_fraction": 0.0})
    return result


def prepare(root):
    cpu_only()
    root.mkdir(parents=True, exist_ok=False)
    old = read(REFERENCE / "scope.json")
    all_windows = read(DESIGN / "fixed_windows.json")["windows"]
    rows = []
    fields = ("key", "dataset", "qid", "vid", "query", "query_condition", "duration",
              "annotation_duration", "source_video", "video_path", "media_sha256",
              "qa_source", "qa_input_source", "single_tg_source", "grid_seconds")
    for source in old["cases"]:
        row = {k: source[k] for k in fields}
        row.update(windows=[w for w in all_windows if w["case_key"] == row["key"]], reuse_tg=False)
        rows.append(row)
    check_scope(rows)
    shard_limits = assign_shards(rows)
    spec = {k: old[k] for k in ("model", "vendor", "model_revision", "model_manifest_sha256",
                                "upstream_commit", "fps", "max_frames", "visual_tokens", "context",
                                "max_pts_drift_seconds")}
    spec.update(version=VERSION, cases=rows, total_cases=40, reused_cases=0, source_runs=old["source_runs"],
                execution_authorized=True, authorization="User explicitly clarified: qv、mrhisum各20条视频",
                budget_owner=VERSION + ": independent bounded 40-video test; no previous budget transfers",
                maximum_unique_questions=sum(shard_limits), max_attempts=sum(shard_limits),
                max_attempts_per_shard=shard_limits,
                max_logical_input_tokens=sum(shard_limits) * spec["context"], generated_tokens=0,
                max_worker_starts=4, max_concurrent_gpus=4, max_worker_seconds=5400,
                max_gpu_seconds=21600, max_queue_seconds=7200, max_stall_seconds=600,
                min_free_disk_bytes=50 * 1024**3, retries=0, batch_size=1,
                max_cpu_workers=4, new_cache_equivalence_or_shadow_calls=0,
                policy="L1_DECISION_TYPES_20261116_V2_CONDITIONAL", threshold=0.70,
                reported_arms=["C_conditional_L1", "QA5_original", "TG_single"],
                old_successes_reused_only_after_input_contract_match=True,
                failure_policy="No retries; stop on technical/contract failure, retain all40 in denominator with zero credit",
                labels_policy="Previously viewed development subsets; read label values only after prediction freeze",
                cache_policy="Official serial Cached, no batching patch; no uncached equivalence claim",
                no_new_TG_audio_L2_L3_or_rewatch=True)
    write_json(root / "scope.json", spec)
    for src, dst in [(DESIGN / "prompt_templates.json", "prompt_templates.json"),
                     (REFERENCE / "model_manifest.json", "model_manifest.json"),
                     (REFERENCE / "evaluation_binding.json", "evaluation_binding.json"),
                     (REFERENCE / "metric_sources.json", "metric_sources.json")]:
        shutil.copy2(src, root / dst)
    protected = {str(p): file_digest(p) for p in [DESIGN / "manifest.json", DESIGN / "fixed_windows.json",
        DESIGN / "prompt_templates.json", REFERENCE / "scope.json", PILOT / "requests.jsonl",
        PILOT / "results.json", PILOT / "preparation.json", REFERENCE / "results.json"]}
    # The pilot's serial path and all existing conditional semantics must remain identical.
    for name in ("decision_types.py", "decision_prompts.py", "batched_decision_qa.py", "official.py"):
        prior = PILOT / "source_snapshot/highlightjev" / name
        if file_digest(prior) != file_digest(Path(__file__).parent / name):
            raise ValueError("Pilot execution semantics changed: " + name)
        protected[str(prior)] = file_digest(prior)
    for row in rows:
        key = row["key"]
        folder, source = root / "inputs" / key, REFERENCE / "inputs" / key
        folder.mkdir(parents=True)
        for src, dst in [("input.json", "input.json"), ("cpu_complete.json", "reference_cpu_complete.json"),
                         ("qa_contracts.json", "original_qa_contracts.json")]:
            shutil.copy2(source / src, folder / dst)
            protected[str(source / src)] = file_digest(source / src)
        record = read(folder / "input.json")
        for w in row["windows"]:
            pts = [v for v in record["decoded_pts"] if w["start_seconds"] <= v < w["end_seconds"]]
            if pts != w["target_decoded_pts_seconds"]:
                raise ValueError("Frozen target PTS assignment changed")
        for src in [Path(row["qa_source"]), Path(row["single_tg_source"])]:
            for name in ("dense.json", "complete.json"):
                protected[str(src / name)] = file_digest(src / name)
        if (PILOT / "cases" / key / "conditional.json").exists():
            for p in [PILOT / "cases" / key / "conditional.json", PILOT / "inputs" / key / "questions.json",
                      PILOT / "inputs" / key / "contracts.json", PILOT / "inputs" / key / "input.json"]:
                protected[str(p)] = file_digest(p)
    write_json(root / "protected_sources.json", protected)
    write_json(root / "prior_predictions.json", {"files": protected})
    print(json.dumps({"cases": 40, "windows": len(all_windows), "max_questions": sum(shard_limits),
                      "qv_source_videos": len({r["source_video"] for r in rows if r["dataset"] == "qv"})}), flush=True)


def prepare_one(root, key):
    cpu_only()
    import torch

    from .tg_full import prepare_pixels

    torch.set_num_threads(2)
    root = Path(root)
    spec = read(root / "scope.json")
    row = next(r for r in spec["cases"] if r["key"] == key)
    folder = root / "inputs" / key
    if (folder / "decision_cpu.json").exists():
        raise ValueError("CPU case already prepared")
    pixel_receipt = prepare_pixels(root, key)
    record = read(folder / "input.json")
    processor = load_processor(spec["model"])
    end_id = processor.tokenizer.convert_tokens_to_ids("<|vision_end|>")
    video_id = processor.tokenizer.convert_tokens_to_ids("<|video_pad|>")
    prefix = read(folder / "original_qa_contracts.json")[0]["visual_prefix_sha256"]
    items, contracts = questions(row, row["windows"], read(root / "prompt_templates.json")), []
    for item in items:
        q = item["question"]
        batch = make_batch(processor, record, q, spec["context"])
        ids = batch["input_ids"][0]
        ends = ((ids == end_id) & (torch.roll(ids, 1) == video_id)).nonzero().flatten()
        if not len(ends):
            raise ValueError("Missing official video prefix")
        split = int(ends[-1]) + 1
        if (tensor_digest(ids[:split]) != prefix or not batch["score_mask"].all()
                or batch["score_mask"].shape != (1, len(q["options"]))
                or batch["decision_tasks"].tolist() != [1]):
            raise ValueError("Official QA prefix/task/options changed")
        contracts.append({"id": q["id"], "input_tokens": ids.numel(), "prefix_tokens": split,
                          "prefix_sha256": prefix, "input_ids_sha256": tensor_digest(batch["input_ids"]),
                          "score_mask_sha256": tensor_digest(batch["score_mask"]), "options_count": len(q["options"])})
    reused = {}
    pilot_result = PILOT / "cases" / key / "conditional.json"
    if pilot_result.exists():
        if file_digest(folder / "input.json") != file_digest(PILOT / "inputs" / key / "input.json"):
            raise ValueError("Pilot visual input differs")
        old_items = read(PILOT / "inputs" / key / "questions.json")
        reused = matched_reuse(items, old_items, read(pilot_result)["answers"])
        prior_calls = {r["question"]["id"]: r for r in map(json.loads, (PILOT / "requests.jsonl").read_text().splitlines())
                       if r["status"] == "complete" and r["phase"] in {"conditional_initial", "conditional_followup"}}
        if any(qid not in prior_calls or p != prior_calls[qid]["probabilities"] for qid, p in reused.items()):
            raise ValueError("Pilot reuse is not supported by successful native serial ledger entries")
        old_contracts = {c["id"]: c for c in read(PILOT / "inputs" / key / "contracts.json")}
        if any(c != old_contracts[c["id"]] for c in contracts if c["id"] in reused):
            raise ValueError("Pilot token contract differs")
    write_json(folder / "reuse.json", {"answers": reused, "source": str(pilot_result) if reused else None,
                                      "source_sha256": file_digest(pilot_result) if reused else None,
                                      "new_model_calls": 0, "batch_validation_used": False})
    write_json(folder / "questions.json", items)
    write_json(folder / "contracts.json", contracts)
    receipt = {"key": key, "questions": len(items), "reused": len(reused),
               "maximum_new_questions": len(items)-len(reused),
               "max_new_logical_tokens": sum(c["input_tokens"] for c in contracts if c["id"] not in reused),
               "max_tokens": max(c["input_tokens"] for c in contracts),
               "pixels_identical": pixel_receipt["original_pixels_and_PTS_identical"],
               "new_model_calls": 0, "cuda_initialized": torch.cuda.is_initialized()}
    if receipt["cuda_initialized"] or receipt["max_tokens"] > spec["context"]:
        raise ValueError("CPU/context contract failure")
    write_json(folder / "decision_cpu.json", receipt)
    return receipt


def preprocess(root):
    cpu_only()
    spec = read(root / "scope.json")
    with (root / "cpu_entered.json").open("x") as f:
        json.dump({"pid": os.getpid(), "time": time.time()}, f)
    receipts = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(prepare_one, root, r["key"]) for r in spec["cases"]]
        for future in concurrent.futures.as_completed(futures):
            receipts.append(future.result())
            atomic(root / "cpu_progress.json", {"completed": len(receipts), "total": 40, "time": time.time()})
            print(json.dumps(receipts[-1]), flush=True)
    limits, tokens = [0]*4, [0]*4
    for row in spec["cases"]:
        r = next(x for x in receipts if x["key"] == row["key"])
        limits[row["shard"]] += r["maximum_new_questions"]
        tokens[row["shard"]] += r["max_new_logical_tokens"]
    spec.update(max_attempts=sum(limits), max_attempts_per_shard=limits,
                max_logical_input_tokens=sum(tokens), max_tokens_per_shard=tokens,
                reused_questions=sum(r["reused"] for r in receipts))
    write_json(root / "scope.json", spec)
    write_json(root / "cpu_prepared.json", {"cases": receipts, "new_model_calls": 0,
               "cuda_initialized": False, "maximum_questions": sum(limits), "max_logical_tokens": sum(tokens)})


def freeze(root):
    cpu_only()
    spec = read(root / "scope.json")
    check_scope(spec["cases"])
    review = read(root / "cpu_review.json")
    for path, sha in review["tested_sources"].items():
        if file_digest(path) != sha:
            raise ValueError("Runner changed after CPU review")
    prior_calls = {r["question"]["id"]: r for r in map(json.loads, (PILOT / "requests.jsonl").read_text().splitlines())
                   if r["status"] == "complete" and r["phase"] in {"conditional_initial", "conditional_followup"}}
    reused, count, tokens = 0, 0, 0
    for row in spec["cases"]:
        folder = root / "inputs" / row["key"]
        answers = read(folder / "reuse.json")["answers"]
        items = read(folder / "questions.json")
        contracts = read(folder / "contracts.json")
        if items != questions(row, row["windows"], read(root / "prompt_templates.json")):
            raise ValueError("CPU-prepared prompts changed")
        current = {i["question"]["id"]: i["question"] for i in items}
        if any(qid not in prior_calls or p != prior_calls[qid]["probabilities"]
               or current[qid] != prior_calls[qid]["question"] for qid, p in answers.items()):
            raise ValueError("Reuse not backed by successful native serial ledger")
        receipt = read(folder / "decision_cpu.json")
        if not receipt["pixels_identical"] or receipt["cuda_initialized"] or receipt["new_model_calls"]:
            raise ValueError("Invalid CPU receipt")
        reused += len(answers)
        count += len(items)-len(answers)
        tokens += sum(c["input_tokens"] for c in contracts if c["id"] not in answers)
    if (reused != spec["reused_questions"] or count != spec["max_attempts"]
            or tokens != spec["max_logical_input_tokens"]):
        raise ValueError("Compiled independent budget does not reconcile")
    freeze_sources(root)


def verify(root, shard=None):
    spec = read(root / "scope.json")
    check_scope(spec["cases"])
    if (spec["version"] != VERSION or not spec["execution_authorized"] or spec["batch_size"] != 1
            or spec["retries"] != 0 or spec["max_worker_starts"] != 4
            or spec["max_attempts"] != sum(spec["max_attempts_per_shard"])
            or spec["max_logical_input_tokens"] != sum(spec["max_tokens_per_shard"])
            or spec["max_gpu_seconds"] != 4 * spec["max_worker_seconds"]):
        raise ValueError("Bounded execution contract changed")
    keys = {r["key"] for r in spec["cases"] if r["shard"] == shard}
    for path, sha in read(root / "preparation.json")["files"].items():
        parts = Path(path).parts
        if shard is not None and parts[0] == "inputs" and parts[1] not in keys:
            continue
        if file_digest(root / path) != sha:
            raise ValueError("Frozen file changed: " + path)
    from .tg_full import verify_prior
    verify_prior(root)
    if digest(read(root / "model_manifest.json")) != spec["model_manifest_sha256"]:
        raise ValueError("Model manifest changed")
    add_vendor(spec["vendor"])
    return spec


def worker(root, index):
    import numpy as np
    import torch

    from .batched_decision_qa import PreparedDecisions
    from .fast_l1 import FastLedger
    from .official import OfficialCachedBackend

    spec = verify(root, index)
    if os.environ.get("CUDA_VISIBLE_DEVICES") != read(root / f"launch_{index}.json")["gpu_uuid"]:
        raise ValueError("Use this run's bounded supervisor")
    shard = root / f"shard_{index}"
    shard.mkdir(exist_ok=False)
    write_json(shard / "started.json", {"pid": os.getpid(), "time": time.time()})
    ledger = FastLedger(shard / "requests.jsonl", spec["max_attempts_per_shard"][index],
                        spec["max_tokens_per_shard"][index], spec["max_worker_seconds"])
    backend, completed, key = None, [], None

    def progress(phase):
        atomic(shard / "progress.json", {"case": key, "phase": phase, "completed": len(completed),
               "attempts": ledger.attempts, "successes": ledger.successes, "tokens": ledger.tokens,
               "max_attempts": ledger.limit, "time": time.time()})

    try:
        processor = load_processor(spec["model"])
        for row in (r for r in spec["cases"] if r["shard"] == index):
            key = row["key"]
            progress("input_and_encoding")
            folder, output = root / "inputs" / key, root / "cases" / key
            output.mkdir(parents=True, exist_ok=False)
            record, items = read(folder / "input.json"), read(folder / "questions.json")
            if items != questions(row, row["windows"], read(root / "prompt_templates.json")):
                raise ValueError("Compiled prompts changed")
            pixels = torch.from_numpy(np.load(folder / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Frozen visual tensor changed")
            if backend is None:
                backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                write_json(shard / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            prepared = PreparedDecisions(backend, items, read(folder / "contracts.json"))
            answers = dict(read(folder / "reuse.json")["answers"])
            reused = len(answers)
            first_attempt, first_tokens, began = ledger.attempts, ledger.tokens, time.monotonic()

            def call(i, phase, items=items, answers=answers, prepared=prepared):
                qid = items[i]["question"]["id"]
                if qid not in answers:
                    answers[qid] = ledger.call(prepared, [i], phase)[0]
                    if ledger.attempts % 10 == 0:
                        progress(phase)

            with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                initial = [i for i, x in enumerate(items) if x["family"] not in {"sufficient", "score"}]
                for i in initial:
                    call(i, "conditional_initial")
                needed, skipped = required_followups(items, answers, row["windows"])
                for i in needed:
                    call(i, "conditional_followup")
                expected = {items[i]["question"]["id"] for i in initial + needed}
                if set(answers) != expected:
                    raise ValueError("Missing required output or forbidden skipped judgment")
                result = [interpret_window(items, answers, w, row["dataset"], True) for w in row["windows"]]
                n = ledger.attempts - first_attempt
                if (stats["queries"] != n or stats["misses"] != int(n > 0) or stats["evictions"] != 0
                        or backend.features._version != backend.feature_version):
                    raise ValueError("Official singleton cache integrity failed")
                cache = dict(stats)
            write_json(output / "conditional.json", {"windows": result, "answers": answers,
                "questions_called": len(initial)+len(needed), "new_questions": n, "reused_questions": reused,
                "questions_skipped": [items[i]["question"]["id"] for i in skipped],
                "conditional_elapsed_seconds": time.monotonic()-began,
                "features_sha256": backend.feature_sha256, "prefix_sha256": backend.prefix_sha256})
            write_json(output / "dense.json", dense_from_windows(result, row["duration"], row["grid_seconds"]))
            write_json(output / "cache.json", cache)
            write_json(output / "cost.json", {"shard": index, "attempts": n, "reused_questions": reused,
                "logical_input_tokens": ledger.tokens-first_tokens, "retries": 0, "batch_size": 1})
            write_json(output / "complete.json", {"files": {name: file_digest(output / name) for name in
                ("conditional.json", "dense.json", "cache.json", "cost.json")}})
            completed.append(key)
            progress("case_complete")
            del call, prepared
        write_json(shard / "complete.json", {"cases": completed, "attempts": ledger.attempts,
            "successes": ledger.successes, "logical_input_tokens": ledger.tokens,
            "peak_allocated_bytes": torch.cuda.max_memory_allocated()})
    except BaseException as exc:
        write_json(shard / "failure.json", {"case": key, "error": repr(exc), "traceback": traceback.format_exc(),
            "completed": completed, "attempts": ledger.attempts, "successes": ledger.successes, "retries": 0})
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "preprocess", "freeze", "queue", "worker", "evaluate"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--shard", type=int)
    args = parser.parse_args()
    if args.action == "worker":
        worker(args.root, args.shard)
    elif args.action == "queue":
        cpu_only()
        from .tg_full import queue
        queue(args.root, verify_fn=verify, module="highlightjev.decision_full")
    elif args.action == "evaluate":
        from .decision_full_eval import evaluate
        evaluate(args.root)
    else:
        {"prepare": prepare, "preprocess": preprocess, "freeze": freeze}[args.action](args.root)


if __name__ == "__main__":
    main()
