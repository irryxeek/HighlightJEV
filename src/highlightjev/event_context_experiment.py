"""Independent paired scoring pilot; old event comparisons and all inputs are immutable."""

import argparse
import concurrent.futures
import json
import multiprocessing
import os
import shutil
import time
import traceback
from pathlib import Path

from .campaign import atomic, read
from .contracts import digest, file_digest, write_json
from .event_context_score import ARMS, RELATIVE, VERSION, export_arm, make_plan
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .run import Ledger
from .tg_full import verify_prior
from .tg_m2m4_pilot import visual_prefix

PROJECT = Path("/home/linyifei/MERIT")
RUNS = Path("/ssd/linyifei/highlightjev/runs")
REFERENCE = RUNS / "event_rank_qv20_mr20_20261117_v1"
WEIGHTS = RUNS / "qa_context_full_qv1550_mr1888_20261117_v1"
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_event_context_qv20_mr20_2026-11-17/v1"
PROTOCOL = PROJECT / "docs/highlightjev_event_context_qv20_mr20_protocol_2026-11-17.md"


def check_plan(spec):
    old = read(REFERENCE / "scope.json")
    limits = {
        "version": VERSION,
        "execution_authorized": True,
        "total_cases": 40,
        "max_attempts": 2760,
        "max_attempts_per_shard": [1390, 1370],
        "max_logical_input_tokens": 67829760,
        "max_worker_starts": 2,
        "max_concurrent_gpus": 2,
        "max_worker_seconds": 1800,
        "max_gpu_seconds": 3600,
        "retries": 0,
        "new_merge_calls": 0,
        "new_weight_calls": 0,
        "new_comparison_calls": 0,
    }
    if any(spec[k] != v for k, v in limits.items()):
        raise ValueError("Independent rescore limits changed")
    rows = spec["cases"]
    if [(r["key"], r["shard"]) for r in rows] != [(r["key"], r["shard"]) for r in old["cases"]]:
        raise ValueError("Original forty-case identities/order changed")
    for r, previous in zip(rows, old["cases"], strict=True):
        for k in (
            "video_path",
            "duration",
            "annotation_duration",
            "media_sha256",
            "query_condition",
            "qa_source",
            "qa_input_source",
        ):
            if r[k] != previous[k]:
                raise ValueError("Frozen original case changed: " + k)
    if [sum(r["formal_questions"] for r in rows if r["shard"] == i) for i in range(2)] != [1390, 1370]:
        raise ValueError("Candidate parent-window budget changed")


def prepare(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU preparation only")
    root.mkdir(parents=True, exist_ok=False)
    old = read(REFERENCE / "scope.json")
    done = read(REFERENCE / "complete.json")
    if done["status"] != "complete" or file_digest(REFERENCE / "results.json") != done["results_sha256"]:
        raise ValueError("Old ranking pilot incomplete or changed")
    prior = dict(read(REFERENCE / "prior_predictions.json")["files"])

    def protect(p):
        prior[str(p)] = file_digest(p)

    for name in (
        "scope.json",
        "results.json",
        "complete.json",
        "all_workers_exited.json",
        "preparation.json",
    ):
        protect(REFERENCE / name)
    for p in REFERENCE.glob("shard_*/requests.jsonl"):
        protect(p)
    rows, plans = [], {}
    for index, previous in enumerate(old["cases"]):
        key = previous["key"]
        folder = root / "inputs" / key
        folder.mkdir(parents=True)
        for name in ("input.json", "reference_cpu_complete.json", "event_plan.json", "reference_curves.json"):
            p = REFERENCE / "inputs" / key / name
            protect(p)
            shutil.copy2(p, folder / name)
        ranking_path = REFERENCE / "cases" / key / "ranking.json"
        completed = read(REFERENCE / "cases" / key / "complete.json")
        for name, sha in completed["files"].items():
            p = ranking_path.parent / name
            if file_digest(p) != sha:
                raise ValueError("Old ranking response changed")
            protect(p)
        protect(ranking_path.parent / "complete.json")
        l1_path = Path(previous["qa_source"]) / "l1.json"
        question_path = Path(previous["qa_input_source"]) / "questions.json"
        weight_path = WEIGHTS / "cases" / key / "weights.json"
        for p in (l1_path, question_path, weight_path):
            protect(p)
        plan = make_plan(
            previous, read(folder / "event_plan.json"), read(ranking_path), read(l1_path), read(question_path)
        )
        plans[key] = plan
        write_json(folder / "score_plan.json", plan)
        shutil.copy2(weight_path, folder / "weights.json")
        curves = read(folder / "reference_curves.json")
        curves[RELATIVE] = [c["score"] for c in read(ranking_path)["prediction"]["dense"]]
        write_json(folder / "reference_curves.json", curves)
        rows.append(
            previous
            | {
                "formal_questions": plan["formal_questions"],
                "arm_order": list(ARMS if index % 2 == 0 else reversed(ARMS)),
            }
        )
    fields = (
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
        "source_runs",
    )
    spec = {k: old[k] for k in fields} | {
        "version": VERSION,
        "cases": rows,
        "total_cases": 40,
        "reused_cases": 0,
        "execution_authorized": True,
        "authorization": "User: academic-research-suite 设计实现方案并小规模测试; preceding task: 获得事件排序后，是否可以在评分时继承上下文",
        "budget_owner": "Independent event-context local-scoring pilot; no transfer of old allowances",
        "max_attempts": 2760,
        "max_attempts_per_shard": [1390, 1370],
        "max_logical_input_tokens": 67829760,
        "max_worker_starts": 2,
        "max_concurrent_gpus": 2,
        "max_worker_seconds": 1800,
        "max_gpu_seconds": 3600,
        "max_queue_seconds": 1800,
        "max_stall_seconds": 300,
        "min_free_disk_bytes": 30 * 1024**3,
        "retries": 0,
        "diagnostic_new_questions": 0,
        "new_merge_calls": 0,
        "new_weight_calls": 0,
        "new_comparison_calls": 0,
        "new_TG_calls": 0,
        "generated_tokens": 0,
        "reference_root": str(REFERENCE),
        "frozen_weight_root": str(WEIGHTS),
        "primary_contrast": "B_event_preferences minus A_event_only",
        "fixed_candidate_windows": 276,
        "fixed_events": 178,
        "cache_policy": "Separate official independent-QA cache context per arm; same encoded video features. Alternate arm order by immutable case index parity.",
        "export": "Replace only fixed 276 original candidate parent windows with new five-dimensional weighted grades. Keep all other old local scores, original overlap projection and selector. No event-anchor offsets.",
        "failure_policy": "No retries. A technical failure stops the owned run. An incomplete arm has zero metric credit on full20 denominator; no selective fallback. U follows existing missing-grade policy.",
        "labels_in_inference": False,
        "old_predictions_rerun": 0,
        "cross_path_equivalence_claimed": False,
    }
    check_plan(spec)
    write_json(root / "scope.json", spec)
    shutil.copy2(PROTOCOL, root / "PROTOCOL.md")
    for name in ("model_manifest.json", "evaluation_binding.json", "metric_sources.json"):
        protect(REFERENCE / name)
        shutil.copy2(REFERENCE / name, root / name)
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ("<|vision_end|>", "<|video_pad|>")]
    totals, maximum, paired_lengths = [0, 0], 0, []
    for row in rows:
        folder, plan = root / "inputs" / row["key"], plans[row["key"]]
        record = read(folder / "input.json")
        original = read(Path(row["qa_input_source"]) / "questions.json")[0]["question"]
        prefix = visual_prefix(
            make_batch(processor, record, original, spec["context"])["input_ids"][0].tolist(), *markers
        )
        contracts = {}
        for arm in ARMS:
            for entry in plan["entries"][arm]:
                q = entry["question"]
                batch = make_batch(processor, record, q, spec["context"])
                tokens = int(batch["input_ids"].numel())
                if (
                    batch["decision_tasks"].tolist() != [1]
                    or int(batch["score_mask"].sum()) != 7
                    or visual_prefix(batch["input_ids"][0].tolist(), *markers) != prefix
                    or tokens > spec["context"]
                ):
                    raise ValueError("QA options, exact original visual prefix, or context budget failed")
                contracts[q["id"]] = {
                    "question_sha256": digest(q),
                    "input_ids_sha256": tensor_digest(batch["input_ids"]),
                    "input_tokens": tokens,
                    "options": 7,
                }
                totals[row["shard"]] += tokens
                maximum = max(maximum, tokens)
        for a, b in zip(plan["entries"][ARMS[0]], plan["entries"][ARMS[1]], strict=True):
            paired_lengths.append(
                contracts[b["question"]["id"]]["input_tokens"]
                - contracts[a["question"]["id"]]["input_tokens"]
            )
        write_json(folder / "contracts.json", contracts)
    if sum(totals) > spec["max_logical_input_tokens"]:
        raise ValueError("Token cap exceeded")
    write_json(
        root / "cpu_contracts.json",
        {
            "formal_questions": 2760,
            "exact_tokens_per_shard": totals,
            "exact_total_logical_tokens": sum(totals),
            "max_input_tokens": maximum,
            "B_minus_A_tokens_min_max": [min(paired_lengths), max(paired_lengths)],
            "original_visual_prefix_identical": True,
            "target_windows": 276,
            "new_model_calls": 0,
            "gpu_allocations": 0,
        },
    )
    write_json(root / "prior_predictions.json", {"files": prior, "completed_predictions_rerun": 0})
    verify_prior(root)
    print(json.dumps(read(root / "cpu_contracts.json")), flush=True)


def preflight(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only preflight")
    from .event_context_pixels import prepare_pixels

    spec = read(root / "scope.json")
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=2, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        futures = [pool.submit(prepare_pixels, str(root), r["key"]) for r in spec["cases"]]
        receipts = []
        for future in concurrent.futures.as_completed(futures):
            receipt = future.result()
            receipts.append(receipt)
            print(
                json.dumps({"pixels_verified": receipt["key"], "completed": len(receipts), "total": 40}),
                flush=True,
            )
    write_json(root / "preflight.json", {"passed": True, "cases": receipts, "new_model_calls": 0})


def freeze(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or not read(root / "preflight.json")["passed"]:
        raise RuntimeError("Successful CPU preflight required")
    review = read(root / "cpu_review.json")
    check_plan(read(root / "scope.json"))
    if not review["passed"] or any(file_digest(p) != sha for p, sha in review["checked_sources"].items()):
        raise ValueError("CPU-reviewed code changed")
    verify_prior(root)
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, target / p.name)
    names = [
        "scope.json",
        "cpu_contracts.json",
        "preflight.json",
        "cpu_review.json",
        "prior_predictions.json",
        "model_manifest.json",
        "evaluation_binding.json",
        "metric_sources.json",
        "metric_preflight.json",
        "PROTOCOL.md",
        "cpu_tests.log",
        "cpu_lint.log",
    ]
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
                raise ValueError("Frozen preparation changed: " + name)
    spec = read(root / "scope.json")
    check_plan(spec)
    add_vendor(spec["vendor"])
    return spec


def worker(root, index):
    import numpy as np
    import torch

    from .full_l1 import release_new_pixels

    spec = verify(root)
    if (
        index not in (0, 1)
        or os.environ.get("CUDA_VISIBLE_DEVICES") != read(root / f"launch_{index}.json")["gpu_uuid"]
    ):
        raise RuntimeError("Bounded supervisor launch required")
    shard = root / f"shard_{index}"
    shard.mkdir(exist_ok=False)
    write_json(shard / "started.json", {"pid": os.getpid(), "time": time.time()})
    atomic(shard / "progress.json", {"phase": "loading", "completed": 0, "attempts": 0, "time": time.time()})
    limit = spec["max_attempts_per_shard"][index]
    ledger = Ledger(
        shard / "requests.jsonl",
        None,
        spec
        | {
            "max_attempts": limit,
            "max_logical_input_tokens": read(root / "cpu_contracts.json")["exact_tokens_per_shard"][index],
        },
    )
    backend, completed, current, used = None, [], None, set()
    try:
        processor = load_processor(spec["model"])
        for row in [r for r in spec["cases"] if r["shard"] == index]:
            current = row["key"]
            folder, output = root / "inputs" / current, root / "cases" / current
            output.mkdir(parents=True, exist_ok=False)
            plan, contracts, record = (
                read(folder / n) for n in ("score_plan.json", "contracts.json", "input.json")
            )
            atomic(
                shard / "progress.json",
                {
                    "phase": "encoding",
                    "case": current,
                    "completed": len(completed),
                    "attempts": ledger.attempts,
                    "time": time.time(),
                },
            )
            if (
                file_digest(folder / "pixels.npy")
                != read(folder / "cpu_complete.json")["files"]["pixels.npy"]
            ):
                raise ValueError("Frozen pixel file changed")
            pixels = torch.from_numpy(np.load(folder / "pixels.npy", allow_pickle=False))
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Frozen pixel tensor changed")
            if backend is None:
                backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                write_json(shard / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            ledger.backend = backend
            l1, weights = read(Path(row["qa_source"]) / "l1.json"), read(folder / "weights.json")
            files, caches, before = {}, {}, ledger.attempts
            for arm in row["arm_order"]:
                responses = {}
                with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                    for entry in plan["entries"][arm]:
                        q = entry["question"]
                        qid, contract = q["id"], contracts[q["id"]]
                        if qid in used:
                            raise ValueError("Duplicate scoring call")
                        batch, audit = backend.cpu_batch(q)
                        if (
                            digest(q) != contract["question_sha256"]
                            or tensor_digest(batch["input_ids"]) != contract["input_ids_sha256"]
                            or audit["input_tokens"] != contract["input_tokens"]
                        ):
                            raise ValueError("Runtime query differs from frozen CPU contract")
                        used.add(qid)
                        responses[qid] = ledger(q, phase=arm)
                        atomic(
                            shard / "progress.json",
                            {
                                "phase": "rescoring",
                                "arm": arm,
                                "case": current,
                                "completed": len(completed),
                                "attempts": ledger.attempts,
                                "time": time.time(),
                            },
                        )
                    cache = dict(stats)
                if (
                    cache["misses"] != 1
                    or cache["hits"] != len(responses) - 1
                    or cache["queries"] != len(responses)
                ):
                    raise ValueError("Official Cached accounting differs")
                caches[arm] = {
                    "cache": cache,
                    "prefix_sha256": backend.prefix_sha256,
                    "feature_id": backend.feature_id,
                }
                prediction = export_arm(
                    plan, arm, responses, l1, weights, row["duration"], row["grid_seconds"]
                )
                for name, data in (
                    (f"{arm}_responses.json", responses),
                    (f"{arm}_prediction.json", prediction),
                ):
                    write_json(output / name, data)
                    files[name] = file_digest(output / name)
                atomic(
                    output / f"{arm}_complete.json",
                    {
                        "status": "complete",
                        "files": {n: sha for n, sha in files.items() if n.startswith(arm)},
                        "attempts": len(responses),
                        "cache_receipt": caches[arm],
                    },
                )
                files[f"{arm}_complete.json"] = file_digest(output / f"{arm}_complete.json")
            if (
                ledger.attempts - before != plan["formal_questions"]
                or caches[ARMS[0]]["prefix_sha256"] != caches[ARMS[1]]["prefix_sha256"]
            ):
                raise ValueError("Paired cache prefix or call accounting differs")
            write_json(
                output / "cache_receipt.json",
                {
                    "arms": caches,
                    "arm_order": row["arm_order"],
                    "same_video_features": True,
                    "cross_path_equivalence_claimed": False,
                },
            )
            files["cache_receipt.json"] = file_digest(output / "cache_receipt.json")
            atomic(
                output / "complete.json",
                {"status": "complete", "key": current, "attempts": ledger.attempts - before, "files": files},
            )
            release_new_pixels(root, current)
            completed.append(current)
        write_json(
            shard / "complete.json",
            {
                "status": "complete",
                "keys": completed,
                "completed": len(completed),
                "attempts": ledger.attempts,
                "successes": ledger.successes,
                "logical_input_tokens": ledger.tokens,
                "ledger_sha256": file_digest(ledger.path),
                "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
            },
        )
        atomic(
            shard / "progress.json",
            {
                "phase": "complete",
                "completed": len(completed),
                "attempts": ledger.attempts,
                "time": time.time(),
            },
        )
    except BaseException as exc:
        write_json(
            shard / "failure.json",
            {
                "case": current,
                "error": repr(exc),
                "traceback": traceback.format_exc(),
                "completed": completed,
                "attempts": ledger.attempts,
                "successes": ledger.successes,
                "logical_input_tokens": ledger.tokens,
                "retry": False,
            },
        )
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "preflight", "freeze", "queue", "worker", "evaluate"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--shard", type=int)
    args = parser.parse_args()
    if args.action == "queue":
        from .tg_full import queue

        queue(args.root, verify_fn=verify, module="highlightjev.event_context_experiment")
    elif args.action == "worker":
        worker(args.root, args.shard)
    elif args.action == "evaluate":
        from .event_context_analysis import evaluate

        evaluate(args.root)
    else:
        globals()[args.action](args.root)


if __name__ == "__main__":
    main()
