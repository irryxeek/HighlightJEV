"""Freeze all released QV validation queries and all locally verified Mr.HiSum test videos."""

import concurrent.futures
import itertools
import json
import math
import os
import shutil
from pathlib import Path

from .campaign import read
from .contracts import digest, file_digest, write_json
from .dataset_input import question_items
from .prompts import prompt_digest

RUNS = Path("/ssd/linyifei/qvhighlights-zeroshot")
QV = RUNS / "runs/reze_val_v2"
MR = RUNS / "reze_mrhisum_full1888_v2"
DATA = Path("/ssd/linyifei/longvt-repro/benchmark_data/MR.HiSum")
PILOT = Path("/ssd/linyifei/highlightjev/runs/l1_qv20_mrhisum10_20261112_v2")


def jsonl(path):
    with Path(path).open() as stream:
        return [json.loads(line) for line in stream]


def balance_cases(qv, mr, shards=4):
    """Interleave datasets, greedily balance only pre-inference request counts."""
    loads = [0] * shards
    rows = []
    for a, b in itertools.zip_longest(qv, mr):
        for row in (a, b):
            if row is None:
                continue
            row = dict(row)
            row["formal_questions"] = 5 * math.ceil(row["duration"] / 3)
            row["new_attempts"] = 0 if row.get("reuse") else row["formal_questions"] + 2
            row["shard"] = min(range(shards), key=lambda i: (loads[i], i))
            loads[row["shard"]] += row["new_attempts"]
            rows.append(row)
    if len({r["key"] for r in rows}) != len(rows):
        raise ValueError("Duplicate case identity")
    return rows, loads


def collect_cases():
    qv_binding = read(QV / "binding.json")
    qv_rows = jsonl(QV / "inference.jsonl")
    if len(qv_rows) != 1550 or len({r["qid"] for r in qv_rows}) != 1550:
        raise ValueError("Expected all 1550 released validation queries")
    qv = [{**{k: r[k] for k in ("qid", "vid", "query", "duration", "video_path")},
        "key": f"qv_{r['qid']}", "dataset": "qv", "query_condition": r["query"], "grid_seconds": 2,
        "source_video": r["vid"].rsplit("_", 2)[0], "media_sha256": qv_binding["video_sha256"][r["vid"]],
        "historical_prediction": str(QV / "records" / f"{r['qid']}.json"), "reuse": None} for r in qv_rows]
    old = {r["vid"]: (i, r) for i in range(2) for r in jsonl(MR / f"shard_{i}/inference.jsonl")}
    plan, split = read(MR / "plan.json"), read(DATA / "annotations/mr_hisum_split.json")
    availability = read(DATA / "availability.json")
    receipts = read(availability["media_index"])
    eligible = {v for v in split["test_keys"] if receipts[v]["status"] == "downloaded_verified"}
    if (len(split["test_keys"]) != 2000 or len(old) != 1888 or set(old) != set(plan["selected_ids"])
            or set(old) != eligible):
        raise ValueError("Mr.HiSum availability changed: review full scope before freezing")
    pilot = read(PILOT / "scope.json")
    reuse = {r["vid"]: r for r in pilot["cases"] if r["dataset"] == "mrhisum"}
    if len(reuse) != 10 or {r["qid"] for r in pilot["cases"] if r["dataset"] == "qv"} & {r["qid"] for r in qv}:
        raise ValueError("Pilot identity or train/validation split overlap changed")
    mr = []
    for vid in plan["selected_ids"]:
        index, r = old[vid]
        row = {**{k: r[k] for k in ("qid", "vid", "query", "duration", "video_path", "media_sha256")},
            "key": f"mrhisum_{vid}", "dataset": "mrhisum", "query_condition": None, "grid_seconds": 1,
            "source_video": vid, "historical_prediction": str(MR / f"shard_{index}/predictions/{vid}.json"),
            "reuse": None}
        if vid in reuse:
            previous = reuse[vid]
            for k in ("key", "query_condition", "duration", "media_sha256", "grid_seconds"):
                if row[k] != previous[k]:
                    raise ValueError("Pilot reuse identity changed")
            row["reuse"] = str(PILOT / f"shard_{previous['shard']}" / previous["key"])
        mr.append(row)
    excluded = [{"vid": vid, "status": receipts[vid]["status"]} for vid in split["test_keys"] if vid not in eligible]
    return qv, mr, excluded


def check_media(row):
    p = Path(row["video_path"])
    if not p.is_file() or file_digest(p) != row["media_sha256"]:
        raise ValueError("Missing or changed frozen media: " + row["key"])
    return {"path": str(p), "sha256": row["media_sha256"], "bytes": p.stat().st_size}


def validate_reused_questions(stored, row):
    if digest(stored) != digest(question_items(row)):
        raise ValueError("Pilot prompt does not match full-run condition")


def prepare(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Manifest preparation must be CPU-only")
    root.mkdir(parents=True, exist_ok=False)
    qv, mr, excluded = collect_cases()
    cases, counts = balance_cases(qv, mr)
    old = read(PILOT / "scope.json")
    for name, sha in read(PILOT / "preparation.json")["source_files"].items():
        if file_digest(name) != sha:
            raise ValueError("Original L1 implementation changed")
    spec = {k: old[k] for k in ("model", "model_manifest_sha256", "model_revision", "vendor", "upstream_commit",
        "fps", "max_frames", "visual_tokens", "context", "window_seconds", "max_pts_drift_seconds", "tail_policy",
        "unknown", "projection", "dataset_metrics")}
    spec.update(version="original_l1_full_qv1550_mr1888_20261113_v2", cases=cases,
        authorization="User requested full QV and Mr.HiSum evaluation, explicitly selected original L1 only",
        execution_authorized=True, budget_owner="independent original-L1 full evaluation; no old allowances transferred",
        prompt_sha256=prompt_digest(), max_attempts=sum(counts), max_attempts_per_shard=counts,
        max_logical_input_tokens=sum(counts) * spec["context"], generated_tokens=0,
        max_worker_starts=4, max_concurrent_gpus=4, max_seconds_per_worker=36 * 3600,
        max_gpu_seconds_total=4 * 36 * 3600, max_stall_seconds=1800, max_cpu_case_seconds=900,
        retries=0, min_free_disk_bytes=50 * 2**30, max_new_run_bytes=40 * 2**30,
        pixel_retention="Only new temporary pixels.npy deleted after durable completed prediction; hashes/PTS/raw media retained",
        cache_contract="Cached repeat <=1e-5 and one prefix miss hard checks; fresh path diagnostic only",
        label_policy="Inference manifests contain no saliency/interval labels; labels read after all workers exit",
        pilot_reused_cases=10, pilot_reused_successes=3095, pilot_run=str(PILOT),
        evaluation_scope={"qv_val": 1550, "mr_available_test": 1888, "mr_official_test": 2000,
                          "mr_unavailable_or_timeline_review": 112},
        no_new_M2_M4=True, L2_L3_run=False)
    if spec["max_attempts"] != 1031971:
        raise ValueError("Unexpected complete original-L1 request count")
    write_json(root / "scope.json", spec)
    write_json(root / "excluded_media.json", {"official_test": 2000, "available_test": 1888,
                                             "excluded": excluded, "not_model_failures": True})
    shutil.copy2(PILOT / "model_manifest.json", root / "model_manifest.json")
    unique = {r["video_path"]: r for r in cases}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        media = list(pool.map(check_media, unique.values()))
    write_json(root / "media_verification.json", {"checked": len(media), "files": media, "new_model_calls": 0})
    binding = read(PILOT / "evaluation_binding.json")
    qv_labels = Path(binding["qv_official_source"]) / "data/highlight_val_release.jsonl"
    binding.update(qv_labels=str(qv_labels), qv_labels_sha256=file_digest(qv_labels), qv_reze=str(QV), mr_reze=str(MR))
    for k in ("qv_direct", "mr_control"):
        binding.pop(k, None)
    sources = [qv_labels, DATA / "annotations/mr_hisum_split.json", QV / "binding.json", QV / "inference.jsonl",
               MR / "plan.json", DATA / "availability.json"]
    sources += [Path(r["historical_prediction"]) for r in cases]
    sources += [Path(p) for p in binding["files_sha256"] if p.endswith(".py")]
    binding["files_sha256"] = {str(p): file_digest(p) for p in sources}
    write_json(root / "evaluation_binding.json", binding)
    reuse_audit = {}
    for row in (r for r in cases if r["reuse"]):
        source, dest = Path(row["reuse"]), root / "cases" / row["key"]
        receipt = read(source / "complete.json")
        for name, sha in receipt["files"].items():
            if file_digest(source / name) != sha:
                raise ValueError("Pilot prediction changed")
        inp = PILOT / "inputs" / row["key"]
        old_frozen = read(PILOT / "preparation.json")["files"]
        if file_digest(inp / "cpu_complete.json") != old_frozen[str((inp / "cpu_complete.json").relative_to(PILOT))]:
            raise ValueError("Original pilot input receipt changed")
        for name, sha in read(inp / "cpu_complete.json")["files"].items():
            if file_digest(inp / name) != sha:
                raise ValueError("Original pilot input changed")
        validate_reused_questions(read(inp / "questions.json"), row)
        dest.mkdir(parents=True)
        for name in ("l1.json", "dense.json", "complete.json", "cache_validation.json"):
            shutil.copy2(source / name, dest / name)
        target = root / "inputs" / row["key"]
        target.mkdir(parents=True)
        for name in ("input.json", "questions.json", "input_contract.json", "cpu_complete.json"):
            shutil.copy2(inp / name, target / name)
        reuse_audit[row["key"]] = {"source": str(source), "source_receipt_sha256": file_digest(source / "complete.json"),
            "source_input_receipt_sha256": file_digest(inp / "cpu_complete.json"),
            "source_predictions": receipt["files"], "new_attempts": 0,
            "old_call_cost_is_not_new": True, "old_successes": row["formal_questions"] + 2}
    write_json(root / "reuse.json", reuse_audit)
    print(json.dumps({"prepared_cases": len(cases), "new_attempts": sum(counts), "per_shard": counts,
                      "reused_cases": len(reuse_audit), "unavailable_Mr": len(excluded)}), flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    prepare(parser.parse_args().root)
