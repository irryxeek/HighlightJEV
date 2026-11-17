"""Label-blind dataset input preparation for the fixed QV20 / Mr.HiSum10 pilot."""

import json
import math
import subprocess
from dataclasses import asdict
from pathlib import Path

from .contracts import DIMENSIONS, file_digest, windows, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .prompts import score_question

RESEARCH = Path("/home/linyifei/MERIT")
MR_PREVIOUS = Path("/ssd/linyifei/qvhighlights-zeroshot/revalue_generic_highlight_mrhisum10_core_v1_2026-11-10")
QV_SOURCE = RESEARCH / "comparisons/qwen_direct/grounding_qv20_v1_2026-10-29/inputs.json"


def selected_cases():
    qv = json.loads(QV_SOURCE.read_text())
    mr = json.loads((MR_PREVIOUS / "rows10.json").read_text())
    if len(qv) != 20 or len(mr) != 10:
        raise ValueError("Expected the complete historical QV20 and Mr.HiSum10 selections")
    rows = []
    for dataset, source in (("qv", qv), ("mrhisum", mr)):
        for i, r in enumerate(source):
            rows.append({k: r[k] for k in ("qid", "vid", "query", "duration", "video_path", "media_sha256")} |
                        {"key": f"{dataset}_{r['qid']}", "dataset": dataset,
                         "query_condition": r["query"] if dataset == "qv" else None,
                         "grid_seconds": 2 if dataset == "qv" else 1,
                         "shard": i % 2 + (0 if dataset == "qv" else 2)})
    if len({r["key"] for r in rows}) != 30:
        raise ValueError("Duplicate fixed case identity")
    return rows


def question_items(row, step=3.0):
    items = []
    for t in windows(row["duration"], step):
        for d in DIMENSIONS:
            q = score_question(t, d, query=row["query_condition"])
            q["id"] = row["key"] + ":" + q["id"]
            items.append({"interval": asdict(t), "dimension": d, "question": q})
    return items


def validate_media_tail(dataset, annotation_duration, sampled_duration):
    if dataset == "mrhisum":
        # Native labels include the final partly observed one-second cell.
        if math.ceil(sampled_duration) != annotation_duration:
            raise ValueError("Media does not cover the last native annotation cell")
    elif abs(annotation_duration - sampled_duration) > 0.25:
        raise ValueError("Media does not cover the annotation time domain")


def prepare_case(root, key):
    import numpy as np
    import torch
    from transformers.video_utils import VideoMetadata

    torch.set_num_threads(2)
    root = Path(root)
    spec = json.loads((root / "scope.json").read_text())
    row = next(r for r in spec["cases"] if r["key"] == key)
    target = root / "inputs" / key
    target.mkdir(parents=True, exist_ok=False)
    add_vendor(spec["vendor"])
    from timejev.vision import resolution_for_budget
    from videojev_hf.videojev_temporal import pair_timeline
    from videojev_hf.videojev_video import read_video

    if file_digest(row["video_path"]) != row["media_sha256"]:
        raise ValueError(f"Historical media changed: {key}")
    header = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", row["video_path"]],
        text=True))
    processor = load_processor(spec["model"])
    sample = read_video({"video_path": row["video_path"], "duration": row["duration"]},
                        spec["fps"], max_frames=spec["max_frames"])
    validate_media_tail(row["dataset"], row["duration"], sample["sampled_duration"])
    n, h, w, _ = sample["video"].shape
    resolution = resolution_for_budget(processor, n, h, w, spec["visual_tokens"])
    native = processor.video_processor(videos=[sample["video"]],
        video_metadata=[VideoMetadata(total_num_frames=n, fps=sample["fps"], frames_indices=list(range(n)))],
        do_sample_frames=False, size={"shortest_edge": processor.video_processor.size["shortest_edge"],
            "longest_edge": n * resolution["max_frame_pixels"]}, return_tensors="pt")
    pixels, grid = native["pixel_values_videos"], native["video_grid_thw"][0].tolist()
    times, bounds = pair_timeline(sample["times"], sample["sampled_duration"])
    drift = float(np.max(np.abs(sample["times"] - sample["decoded_times"])))
    if drift > spec["max_pts_drift_seconds"]:
        raise ValueError(f"Nominal/decoded PTS mismatch: {key}, {drift}")
    record = {"video_path": row["video_path"], "video_sha256": row["media_sha256"],
        "frames": n, "fps": sample["fps"], "requested_fps": spec["fps"],
        "sampling_mode": sample["sampling_mode"], "grid_thw": grid, "tokens": int(np.prod(grid)) // 4,
        "score_times": times.tolist(), "score_bounds": bounds.tolist(),
        "sampled_duration": sample["sampled_duration"], "target_duration": row["duration"],
        "media_duration": sample["media_duration"], "header_duration": float(header["format"]["duration"]),
        "requested_times": sample["times"].tolist(), "decoded_pts": sample["decoded_times"].tolist(),
        "max_pts_drift_seconds": drift, "prefix_time_policy": "official nominal sampling pair midpoints",
        "raw_rgb_sha256": tensor_digest(torch.from_numpy(sample["video"])),
        "pixels_sha256": tensor_digest(pixels), "resolution": resolution,
        "model_manifest_sha256": spec["model_manifest_sha256"]}
    np.save(target / "pixels.npy", pixels.numpy(), allow_pickle=False)
    write_json(target / "input.json", record)
    items = question_items(row, spec["window_seconds"])
    audit = []
    for item in items:
        batch = make_batch(processor, record, item["question"], spec["context"])
        audit.append({"id": item["question"]["id"], "tokens": batch["input_ids"].shape[1],
                      "input_ids_sha256": tensor_digest(batch["input_ids"])})
    write_json(target / "questions.json", items)
    write_json(target / "input_contract.json", audit)
    receipt = {"key": key, "question_count": len(items), "windows": math.ceil(row["duration"] / 3),
        "max_tokens": max(x["tokens"] for x in audit), "frames": n, "visual_tokens": record["tokens"],
        "files": {name: file_digest(target / name) for name in
                  ("pixels.npy", "input.json", "questions.json", "input_contract.json")},
        "new_model_calls": 0, "cuda_initialized": torch.cuda.is_initialized()}
    if receipt["cuda_initialized"]:
        raise RuntimeError("CPU preparation unexpectedly initialized CUDA")
    write_json(target / "cpu_complete.json", receipt)
    return receipt
