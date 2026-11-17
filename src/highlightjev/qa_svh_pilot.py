"""Three complete SVH timelines: ordinal value QA on the frozen TG observation grid."""

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import math
import multiprocessing
import os
import shutil
import time
import traceback
from pathlib import Path

from .campaign import atomic, read
from .contracts import DIMENSIONS, Interval, file_digest, grade, write_json
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive
from .prompts import ANCHORS, UNKNOWN, score_question
from .tg_full import verify_prior
from .tg_m2m4_pilot import COMMON, OLD_SUFFIX, RULES, visual_prefix
from .tg_svh_sport import restore_pixels
from .tg_svhighlights import official_metrics, project_svh

VERSION = "SVH_QA_PILOT_20261115_V1"
PROJECT = Path("/home/linyifei/MERIT")
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_svh_qa3_2026-11-15"
REPORT = PROJECT / "docs/highlightjev_svh_qa3_results_2026-11-15.md"
OLD_ARMS = ("TG_single", "TG5_sport_max", "TG5_sport_mean", "TG5_context_weighted")
QA_ARMS = ("QA5_max", "QA5_mean", "QA5_context_weighted")
ARMS = OLD_ARMS + QA_ARMS
METRICS = ("HL-mAP", "HL-Hit1", "HL-Hitk", "HL-IoU")


def select_rows(rows):
    """Fixed identifier hash, accepting the first three different sports; no predictions/labels."""
    if len(rows) != 35 or len({r["key"] for r in rows}) != 35:
        raise ValueError("Require the original thirty-five identities")
    order = sorted(rows, key=lambda r: hashlib.sha256((VERSION + ":" + r["key"]).encode()).hexdigest())
    selected = []
    for row in order:
        if row["sport"] not in {r["sport"] for r in selected}:
            selected.append(row | {"original_shard": row["shard"], "shard": len(selected)})
        if len(selected) == 3:
            return selected
    raise ValueError("Need three different available sports")


def questions(row, record):
    if record["grid_thw"][0] != 256 or len(record["score_bounds"]) != 256:
        raise ValueError("Expected the complete frozen 256-cell grid")
    result = []
    for i, (start, end) in enumerate(record["score_bounds"]):
        interval = Interval(f"{row['key']}:cell_{i:03d}", start, end)
        for d in DIMENSIONS:
            q = score_question(interval, d, stage="SVH_QA", query=row["query_condition"])
            q["query"] += " Existing value definition: " + RULES[d] + ". " + COMMON + OLD_SUFFIX
            result.append({"cell_index": i, "dimension": d, "question": q})
    return result


def aggregate_cell(distributions, weights):
    """Unknown is missing evidence, never an observed zero-value judgment."""
    if set(distributions) != set(DIMENSIONS) or set(weights) != set(DIMENSIONS):
        raise ValueError("Five dimension judgments and frozen global weights are required")
    if not all(math.isfinite(x) and 0 <= x <= 1 for x in weights.values()) or not math.isclose(
        sum(weights.values()), 1.0, abs_tol=1e-12
    ):
        raise ValueError("Invalid frozen importance weights")
    judgments = {d: grade(distributions[d]) for d in DIMENSIONS}
    known = {d: j["score"] for d, j in judgments.items() if j["score"] is not None}
    mass = sum(weights[d] for d in known)
    scores = {
        "QA5_max": max(known.values()) if known else None,
        "QA5_mean": sum(known.values()) / len(known) if known else None,
        "QA5_context_weighted": sum(weights[d] * s for d, s in known.items()) / mass if mass > 0 else None,
    }
    # The old projection validates [0,1]. This is one affine map of numeric grades
    # and the declared -1 unknown sentinel; it preserves ranking through projection.
    exported = {a: (s + 1.0) / 6.0 if s is not None else 0.0 for a, s in scores.items()}
    return {
        "judgments": judgments,
        "known_dimensions": list(known),
        "known_weight_mass": mass,
        "scores_0_to_5": scores,
        "export_scores": exported,
    }


def check_plan(spec):
    reference = read(Path(spec["reference_root"]) / "scope.json")
    if spec["version"] != VERSION or spec["cases"] != select_rows(reference["cases"]):
        raise ValueError("Frozen three-video selection changed")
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
        if spec[field] != reference[field]:
            raise ValueError("Original model/observation changed: " + field)
    limits = {
        "execution_authorized": True,
        "formal_new_questions": 3840,
        "max_attempts": 3840,
        "retries": 0,
        "max_logical_input_tokens": 3840 * 24576,
        "max_worker_starts": 3,
        "max_concurrent_gpus": 3,
        "max_worker_seconds": 900,
        "max_gpu_seconds": 2700,
        "max_attempts_per_shard": [1280, 1280, 1280],
        "max_cpu_workers": 3,
        "new_TG_calls": 0,
        "new_global_weight_calls": 0,
    }
    if any(spec[k] != v for k, v in limits.items()):
        raise ValueError("Independent QA pilot budget changed")


def prepare(root, reference):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preparation")
    previous, done = read(reference / "scope.json"), read(reference / "complete.json")
    if (
        done["status"] != "complete"
        or done["completed"] != 35
        or file_digest(reference / "results.json") != done["results_sha256"]
    ):
        raise ValueError("Require the complete unchanged context-weight experiment")
    rows = select_rows(previous["cases"])
    root.mkdir(parents=True, exist_ok=False)
    protected = dict(read(reference / "prior_predictions.json")["files"])
    protected.update(read(reference / "prediction_freeze.json")["files"])
    protected.update(read(reference / "results.json")["cost"]["ledger_sha256"])
    for name in ("scope.json", "results.json", "complete.json", "preparation.json"):
        protected[str(reference / name)] = file_digest(reference / name)
    spec = {
        k: previous[k]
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
        )
    }
    spec.update(
        version=VERSION,
        cases=rows,
        reference_root=str(reference),
        sport_root=previous["reference_root"],
        original_root=previous["original_root"],
        run_root=str(root),
        total_cases=3,
        reused_cases=0,
        execution_authorized=True,
        authorization="User: 小规模试一下QA；understood as local five-dimensional value-strength QA after SVH TG diagnosis",
        budget_owner="Independent three-video ordinal-QA pilot; no old allowance transfer",
        selection_rule="Sort sha256(VERSION + ':' + key), take first three distinct sports; no score/label access",
        formal_new_questions=3840,
        diagnostic_new_questions=0,
        max_attempts=3840,
        max_attempts_per_shard=[1280] * 3,
        max_logical_input_tokens=3840 * 24576,
        retries=0,
        generated_tokens=0,
        max_worker_starts=3,
        max_concurrent_gpus=3,
        max_worker_seconds=900,
        max_gpu_seconds=2700,
        max_queue_seconds=3600,
        max_stall_seconds=300,
        max_cpu_workers=3,
        max_cpu_prepare_seconds=3600,
        min_free_disk_bytes=30 * 1024**3,
        new_TG_calls=0,
        new_global_weight_calls=0,
        reported_arms=list(ARMS),
        prompt_spec={
            "TG_definitions": RULES,
            "TG_common": COMMON,
            "TG_suffix": OLD_SUFFIX,
            "ordinal_anchors": ANCHORS,
            "unknown": UNKNOWN,
        },
        unknown_policy="U wins ties; exclude unknown axes from aggregation, renormalize known weights; all unknown stays null",
        export_policy="Numeric score s maps to (s+1)/6; null sentinel -1 maps to 0; unchanged overlap projection",
        only_intervention="Local ordinal contribution QA replaces TG matching curves on identical full 256-cell timeline",
        unavoidable_differences="Target-interval instruction, ordinal options, U contract, and output scale differ from native TG",
        labels_previously_viewed=True,
        new_label_access_only_after_prediction_freeze=True,
        failure_policy="No retry/replacement; full three-video denominator; technical incomplete videos get zero metric credit",
        no_new_sampling_audio_L2_L3_or_rewatch=True,
    )
    check_plan(spec)
    write_json(root / "scope.json", spec)
    write_json(
        root / "selection.json",
        {
            "rule": spec["selection_rule"],
            "selected": rows,
            "all35_keys": [r["key"] for r in previous["cases"]],
            "new_label_access": False,
        },
    )
    for name in ("evaluation_binding.json", "svhighlights_eval.py", "model_manifest.json"):
        shutil.copy2(reference / name, root / name)
        protected[str(reference / name)] = file_digest(reference / name)
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ("<|vision_end|>", "<|video_pad|>")]
    receipts = []
    for row in rows:
        key = row["key"]
        src, target = reference / "inputs" / key, root / "inputs" / key
        target.mkdir(parents=True)
        for name in ("input.json", "coverage.json", "tg_contracts.json"):
            shutil.copy2(src / name, target / name)
            protected[str(src / name)] = file_digest(src / name)
        shutil.copy2(src / "cpu_complete.json", target / "reference_cpu_complete.json")
        protected[str(src / "cpu_complete.json")] = file_digest(src / "cpu_complete.json")
        shutil.copy2(reference / "cases" / key / "weights.json", target / "frozen_global_weights.json")
        record = read(target / "input.json")
        expected_prefix = read(src / "qa_contracts.json")[0]["visual_prefix_sha256"]
        items, contracts = questions(row, record), []
        for item in items:
            batch = make_batch(processor, record, item["question"], spec["context"])
            prefix = visual_prefix(batch["input_ids"][0].tolist(), *markers)
            prefix_sha = tensor_digest(batch["input_ids"][0, : len(prefix)])
            if (
                prefix_sha != expected_prefix
                or batch["decision_tasks"].tolist() != [1]
                or batch["score_mask"].sum().item() != 7
            ):
                raise ValueError("Target QA changed the original video prefix or choice contract")
            contracts.append(
                {
                    "id": item["question"]["id"],
                    "input_tokens": batch["input_ids"].numel(),
                    "input_ids_sha256": tensor_digest(batch["input_ids"]),
                    "score_mask_sha256": tensor_digest(batch["score_mask"]),
                    "visual_prefix_sha256": prefix_sha,
                }
            )
        write_json(target / "questions.json", items)
        write_json(target / "qa_contracts.json", contracts)
        receipts.append(
            {
                "key": key,
                "shard": row["shard"],
                "questions": len(items),
                "logical_tokens": sum(c["input_tokens"] for c in contracts),
                "maximum_input_tokens": max(c["input_tokens"] for c in contracts),
            }
        )
        print(json.dumps(receipts[-1]), flush=True)
    maximum = max(r["maximum_input_tokens"] for r in receipts)
    tokens = sum(r["logical_tokens"] for r in receipts)
    if maximum > spec["context"] or tokens > spec["max_logical_input_tokens"]:
        raise ValueError("CPU contracts exceed frozen context/token budget")
    write_json(root / "prior_predictions.json", {"files": protected, "new_TG_calls": 0})
    verify_prior(root)
    write_json(
        root / "cpu_contracts.json",
        {
            "cases": receipts,
            "prepared": 3,
            "exact_logical_tokens_per_shard": [r["logical_tokens"] for r in receipts],
            "exact_total_logical_tokens": tokens,
            "maximum_input_tokens": maximum,
            "new_model_calls": 0,
            "gpu_allocations": 0,
        },
    )


def preprocess(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only restoration")
    spec = read(root / "scope.json")
    with (root / "preprocessing_started.json").open("x") as f:
        json.dump({"pid": os.getpid(), "time": time.time()}, f)
    receipts = []
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=3, mp_context=multiprocessing.get_context("spawn")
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
                    "total": 3,
                    "latest": jobs[job],
                    "time": time.time(),
                    "new_model_calls": 0,
                },
            )
    write_json(root / "pixel_restoration.json", {"prepared": 3, "cases": receipts, "gpu_allocations": 0})


def freeze(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or read(root / "pixel_restoration.json")["prepared"] != 3:
        raise RuntimeError("Complete CPU inputs first")
    spec = read(root / "scope.json")
    check_plan(spec)
    verify_prior(root)
    review = read(root / "cpu_review.json")
    if not review["passed"]:
        raise ValueError("CPU review failed")
    for p, h in review["checked_sources"].items():
        if file_digest(p) != h:
            raise ValueError("CPU-reviewed source changed")
    old = Path(spec["reference_root"]) / "source_snapshot/highlightjev"
    for name in (
        "official.py",
        "contracts.py",
        "prompts.py",
        "run.py",
        "tg_full.py",
        "tg_svh_sport.py",
        "tg_svhighlights.py",
        "tg_m2m4_pilot.py",
    ):
        if file_digest(old / name) != file_digest(Path(__file__).parent / name):
            raise ValueError("Existing model/observation/evaluation/anchor implementation changed: " + name)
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
        for path, sha in read(root / "preparation.json")[group].items():
            if file_digest(root / path) != sha:
                raise ValueError("Frozen preparation changed: " + path)
    spec = read(root / "scope.json")
    check_plan(spec)
    add_vendor(spec["vendor"])
    return spec


def worker(root, index):
    import numpy as np
    import torch

    from .full_l1 import release_new_pixels
    from .run import Ledger

    spec = verify(root)
    if os.environ.get("CUDA_VISIBLE_DEVICES") != read(root / f"launch_{index}.json")["gpu_uuid"]:
        raise RuntimeError("Use the bounded supervisor")
    row = next(r for r in spec["cases"] if r["shard"] == index)
    key = row["key"]
    folder, inputs, output = root / f"shard_{index}", root / "inputs" / key, root / "cases" / key
    folder.mkdir(exist_ok=False)
    output.mkdir(parents=True, exist_ok=False)
    write_json(folder / "started.json", {"pid": os.getpid(), "time": time.time()})
    tokens = read(root / "cpu_contracts.json")["exact_logical_tokens_per_shard"][index]
    ledger = Ledger(
        folder / "requests.jsonl",
        None,
        {
            "max_attempts": 1280,
            "max_logical_input_tokens": tokens,
            "max_worker_seconds": spec["max_worker_seconds"],
        },
    )
    try:
        atomic(
            folder / "progress.json",
            {
                "case": key,
                "phase": "loading",
                "completed": 0,
                "completed_cells": 0,
                "attempts": 0,
                "time": time.time(),
            },
        )
        processor = load_processor(spec["model"])
        record = read(inputs / "input.json")
        if file_digest(inputs / "pixels.npy") != read(inputs / "cpu_complete.json")["files"]["pixels.npy"]:
            raise ValueError("Restored pixel bytes changed")
        pixels = torch.from_numpy(np.load(inputs / "pixels.npy", allow_pickle=False))
        if tensor_digest(pixels) != record["pixels_sha256"]:
            raise ValueError("Restored tensor changed")
        backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
        del pixels
        ledger.backend = backend
        write_json(folder / "model_load_receipt.json", backend.load_audit)
        items, contracts = read(inputs / "questions.json"), read(inputs / "qa_contracts.json")
        if items != questions(row, record):
            raise ValueError("Local QA prompt/target changed")
        weights = read(inputs / "frozen_global_weights.json")["weights"]
        cells, answer = [], {}
        with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
            for item, contract in zip(items, contracts, strict=True):
                q = item["question"]
                batch, info = backend.cpu_batch(q)
                if (
                    q["id"] != contract["id"]
                    or info["input_tokens"] != contract["input_tokens"]
                    or tensor_digest(batch["input_ids"]) != contract["input_ids_sha256"]
                    or tensor_digest(batch["score_mask"]) != contract["score_mask_sha256"]
                    or info["prefix_sha256"] != contract["visual_prefix_sha256"]
                ):
                    raise ValueError("CPU input contract differs at inference")
                answer[item["dimension"]] = list(ledger(q, "pipeline"))
                if item["dimension"] == DIMENSIONS[-1]:
                    i = item["cell_index"]
                    cell = {
                        "index": i,
                        "bounds": record["score_bounds"][i],
                        "option_probabilities": answer,
                        **aggregate_cell(answer, weights),
                    }
                    write_json(output / f"cell_{i:03d}.json", cell)
                    cells.append(cell)
                    answer = {}
                    ledger.answers.clear()
                    atomic(
                        folder / "progress.json",
                        {
                            "case": key,
                            "phase": "local_value_QA",
                            "completed": 0,
                            "completed_cells": len(cells),
                            "total_cells": 256,
                            "attempts": ledger.attempts,
                            "time": time.time(),
                        },
                    )
            if (
                stats["queries"] != 1280
                or stats["misses"] != 1
                or stats["hits"] != 1279
                or stats["evictions"] != 0
                or len(cells) != 256
            ):
                raise ValueError("Incomplete timeline or unexpected official Cached lifecycle")
            cache = dict(stats)
        write_json(
            output / "prediction.json",
            {
                "key": key,
                "bounds": record["score_bounds"],
                "cells": cells,
                "global_weights": weights,
                "new_TG_calls": 0,
                "new_global_weight_calls": 0,
            },
        )
        dense = {
            a: project_svh(
                [c["export_scores"][a] for c in cells],
                record["score_bounds"],
                row["duration"],
                row["n_clips"],
            )
            for a in QA_ARMS
        }
        write_json(output / "dense.json", dense)
        write_json(
            output / "cache_stats.json",
            {
                "stats": cache,
                "prefix_sha256": backend.prefix_sha256,
                "feature_sha256": backend.feature_sha256,
                "feature_id": backend.feature_id,
            },
        )
        if ledger.attempts != 1280 or ledger.successes != 1280 or ledger.tokens != tokens:
            raise ValueError("Shard differs from exact request/token budget")
        files = ["prediction.json", "dense.json", "cache_stats.json"] + [
            f"cell_{i:03d}.json" for i in range(256)
        ]
        write_json(
            output / "complete.json",
            {"status": "complete", "key": key, "files": {n: file_digest(output / n) for n in files}},
        )
        release_new_pixels(root, key)
        write_json(
            folder / "complete.json",
            {
                "completed": 1,
                "keys": [key],
                "attempts": ledger.attempts,
                "successes": ledger.successes,
                "logical_input_tokens": ledger.tokens,
                "ledger_sha256": file_digest(ledger.path),
                "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
            },
        )
        atomic(
            folder / "progress.json",
            {
                "phase": "complete",
                "completed": 1,
                "completed_cells": 256,
                "attempts": ledger.attempts,
                "time": time.time(),
            },
        )
    except BaseException as exc:
        write_json(
            folder / "failure.json",
            {
                "case": key,
                "error": repr(exc),
                "traceback": traceback.format_exc(),
                "attempts": ledger.attempts,
                "logical_input_tokens": ledger.tokens,
                "retry": False,
            },
        )
        raise


def evaluate(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only evaluation")
    spec, exits = verify(root), read(root / "all_workers_exited.json")
    if any(worker_is_alive(root, e) for e in exits["exits"].values()):
        raise ValueError("All workers must exit before evaluation")
    verify_prior(root)
    context, sport, original = (Path(spec[k]) for k in ("reference_root", "sport_root", "original_root"))
    predictions, frozen, missing, quality, dimension_predictions = {}, {}, [], {}, {}
    for row in spec["cases"]:
        key, folder = row["key"], root / "cases" / row["key"]
        base = read(original / "cases" / key / "dense.json")
        five = read(sport / "cases" / key / "dense.json")
        weighted = read(context / "cases" / key / "weighted_prediction.json")
        predictions[key] = {
            OLD_ARMS[0]: [c["score"] for c in base[OLD_ARMS[0]]],
            **{a: [c["score"] for c in five[a]] for a in OLD_ARMS[1:3]},
            OLD_ARMS[3]: [c["score"] for c in weighted["dense"]],
        }
        if not (folder / "complete.json").exists():
            missing.append(key)
            predictions[key].update(dict.fromkeys(QA_ARMS))
            continue
        for name, sha in read(folder / "complete.json")["files"].items():
            if file_digest(folder / name) != sha:
                raise ValueError("New QA result changed before freeze")
            frozen[str(folder / name)] = sha
        pred = read(folder / "prediction.json")
        record = read(root / "inputs" / key / "input.json")
        weights = read(root / "inputs" / key / "frozen_global_weights.json")["weights"]
        if (
            pred["bounds"] != record["score_bounds"]
            or len(pred["cells"]) != 256
            or pred["global_weights"] != weights
        ):
            raise ValueError("Timeline/weight scope changed")
        for i, cell in enumerate(pred["cells"]):
            expected = aggregate_cell(cell["option_probabilities"], weights)
            if (
                cell["index"] != i
                or cell["bounds"] != record["score_bounds"][i]
                or any(cell[k] != v for k, v in expected.items())
            ):
                raise ValueError("Local grade/unknown aggregation differs from protocol")
        dense = {
            a: project_svh(
                [c["export_scores"][a] for c in pred["cells"]],
                record["score_bounds"],
                row["duration"],
                row["n_clips"],
            )
            for a in QA_ARMS
        }
        if dense != read(folder / "dense.json"):
            raise ValueError("QA grid export changed")
        predictions[key].update({a: [c["score"] for c in dense[a]] for a in QA_ARMS})
        dimension_predictions[key] = {}
        for d in DIMENSIONS:
            grades = [c["judgments"][d]["score"] for c in pred["cells"]]
            v = [(x + 1) / 6 if x is not None else 0 for x in grades]
            dimension_predictions[key][d] = [
                c["score"] for c in project_svh(v, record["score_bounds"], row["duration"], row["n_clips"])
            ]
        quality[key] = {
            "native_cells": 256,
            "unknown_questions": sum(c["judgments"][d]["unknown"] for c in pred["cells"] for d in DIMENSIONS),
            "all_unknown_cells": sum(not c["known_dimensions"] for c in pred["cells"]),
            "unknown_per_dimension": {
                d: sum(c["judgments"][d]["unknown"] for c in pred["cells"]) for d in DIMENSIONS
            },
            "score_ranges": {a: [min(predictions[key][a]), max(predictions[key][a])] for a in QA_ARMS},
        }
    write_json(
        root / "prediction_freeze.json",
        {"files": frozen, "missing": missing, "denominator": 3, "labels_opened": False, "new_TG_calls": 0},
    )
    binding = read(root / "evaluation_binding.json")
    if file_digest(binding["labels_path_for_separate_evaluation"]) != binding["labels_sha256"]:
        raise ValueError("Labels changed")
    labels = {
        r["vid"]: r["saliency_scores"] for r in read(Path(binding["labels_path_for_separate_evaluation"]))
    }
    definition = importlib.util.spec_from_file_location("frozen_svh_eval", root / "svhighlights_eval.py")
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
    previous = read(context / "results.json")
    if any(
        per_case[r["key"]][a] != previous["per_case"][r["key"]][a] for r in spec["cases"] for a in OLD_ARMS
    ):
        raise ValueError("Matched controls did not reproduce exactly")
    metrics = {}
    for arm in ARMS:
        valid = [r for r in spec["cases"] if predictions[r["key"]][arm] is not None]
        values = (
            official_metrics(official, {r["vid"]: predictions[r["key"]][arm] for r in valid}, labels)
            if valid
            else dict.fromkeys(METRICS, 0.0)
        )
        metrics[arm] = {m: x * len(valid) / 3 for m, x in values.items()}
    per_dimension = (
        {
            d: official_metrics(
                official,
                {
                    r["vid"]: dimension_predictions[r["key"]][d]
                    for r in spec["cases"]
                    if r["key"] in dimension_predictions
                },
                labels,
            )["HL-mAP"]
            * (3 - len(missing))
            / 3
            for d in DIMENSIONS
        }
        if dimension_predictions
        else dict.fromkeys(DIMENSIONS, 0.0)
    )
    attempts = successes = tokens = 0
    ledger_hashes = {}
    for p in root.glob("shard_*/requests.jsonl"):
        ledger_hashes[str(p)] = file_digest(p)
        for e in (json.loads(line) for line in p.read_text().splitlines()):
            if e["question"]["task"] != "choice" or not e["question"]["id"].startswith("SVH_QA:"):
                raise ValueError("Only registered local QA questions are allowed")
            if e["status"] == "started":
                attempts += 1
                tokens += e["input_tokens"]
            successes += e["status"] == "complete"
    if (
        attempts > 3840
        or tokens > spec["max_logical_input_tokens"]
        or exits["gpu_seconds"] > spec["max_gpu_seconds"]
    ):
        raise ValueError("Independent budget exceeded")
    result = {
        "status": "complete" if not missing else "incomplete",
        "completed": 3 - len(missing),
        "fixed_denominator": 3,
        "missing": missing,
        "metrics": metrics,
        "per_case": per_case,
        "QA_per_dimension_mAP": per_dimension,
        "quality": quality,
        "cost": {
            "attempts": attempts,
            "successes": successes,
            "logical_input_tokens": tokens,
            "generated_tokens": 0,
            "gpu_seconds": exits["gpu_seconds"],
            "worker_starts": exits["worker_starts"],
            "retries": 0,
            "ledger_sha256": ledger_hashes,
        },
        "new_TG_calls": 0,
        "new_global_weight_calls": 0,
        "old_outputs_unchanged": True,
        "not_full35_or_official320": True,
        "statistical_generalization_claimed": False,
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
            "new_TG_calls": 0,
            "new_global_weight_calls": 0,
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
    print(json.dumps({"completed": result["completed"], "metrics": metrics, "quality": quality}), flush=True)


def report_text(result, root):
    lines = [
        "# SVHighlights三场：完整原生时间网格的五维QA小测",
        "",
        f"完成 {result['completed']}/3 场；同一固定三场的比较，不是35场总体结果。",
        "",
        "| 方法 | mAP | Hit1 | Hitk | IoU |",
        "|---|---:|---:|---:|---:|",
    ]
    for a, m in result["metrics"].items():
        lines.append(f"| {a} | " + " | ".join(f"{m[k]:.2f}" for k in METRICS) + " |")
    lines += ["", "## 逐场AP", "", "| 视频 | " + " | ".join(ARMS) + " |", "|---|" + "---:|" * len(ARMS)]
    for key, values in result["per_case"].items():
        lines.append(f"| {key} | " + " | ".join(f"{values[a]['HL-mAP']:.2f}" for a in ARMS) + " |")
    lines += ["", "## QA单维与未知", "", "| 维度 | 三场mAP |", "|---|---:|"]
    for d, m in result["QA_per_dimension_mAP"].items():
        lines.append(f"| {d} | {m:.2f} |")
    for key, q in result["quality"].items():
        lines.append(
            f"\n{key}：未知问题 {q['unknown_questions']}/1280；全未知单元 {q['all_unknown_cells']}/256；"
            f"逐维未知 {q['unknown_per_dimension']}。"
        )
    cost = result["cost"]
    lines += [
        "",
        "## 设置与边界",
        "",
        "从原35场按固定ID哈希选三种运动各一场；赛车race_30、排球volleyball_37、冰球ice_hockey_8。未按标签/指标选样。",
        "每场原512帧、同一PTS/像素、256原生时间格，官方Cached QA五维各0–5+U；原TG和视频级权重直接复用。",
        "保留M2/M4价值定义及本地已有分级锚点；新增目标区间和等级选项，故不能当作仅切换模型头的纯因果实验。",
        "未知维不当0分、不参与聚合；加权在已知维间重新归一化，全未知保持null。数值分s统一映射为(s+1)/6，未知哨兵-1映射为0，然后沿用原2秒重叠投影。",
        "主比较为QA与TG使用同一旧上下文权重；max/mean同时报告，不按本轮结果选择最优方案。",
        "只有三场，逐视频差异比汇总更重要；不声称显著性或推广到全35场。技术失败保留全三场分母、给零指标贡献，未知留在评价格。",
        f"新增局部QA {cost['attempts']}/3840，成功 {cost['successes']}；逻辑token {cost['logical_input_tokens']:,}；GPU生命周期 {cost['gpu_seconds']:.3f} 秒；零重试。",
        "没有新增TG、全局权重、音频、局部密采样、回看、L2/L3或批量内核改动；本轮不推送。",
        f"原始产物：`{root}`。",
        f"归档：`{ARCHIVE}`。",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("prepare", "preprocess", "freeze", "queue", "worker", "evaluate"))
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--shard", type=int)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.root, args.reference)
    elif args.action == "worker":
        worker(args.root, args.shard)
    elif args.action == "queue":
        from .tg_full import queue

        queue(args.root, verify_fn=verify, module="highlightjev.qa_svh_pilot")
    else:
        globals()[args.action](args.root)


if __name__ == "__main__":
    main()
