"""Restore original pixels only for authorized NEW full event comparisons."""

import os
import time
from pathlib import Path

from .campaign import read
from .contracts import file_digest, write_json
from .official import add_vendor, tensor_digest


def prepare_pixels(root, key):
    """New comparison inputs only; original RGB, PTS, preprocessing and bytes must match."""
    # This runs in a spawned CPU preprocessing child, never the model worker.
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    import numpy as np
    import torch
    from transformers.video_utils import VideoMetadata

    from .tg_full import cpu_processor

    root = Path(root)
    spec = read(root / "scope.json")
    if spec["version"] != "EVENT_RELATIVE_FULL_20261117_V1" or spec["new_L1_calls"]:
        raise ValueError("Only new full event operations are authorized")
    row = next(r for r in spec["cases"] if r["key"] == key)
    if row["reuse_event"]:
        raise ValueError("Completed event inference must never be prepared for reinference")
    folder = root / "inputs" / key
    if (folder / "cpu_complete.json").exists():
        receipt = read(folder / "cpu_complete.json")
        if any(file_digest(folder / n) != h for n, h in receipt["files"].items()):
            raise ValueError("Prepared pixels changed")
        return receipt
    add_vendor(spec["vendor"])
    from timejev.vision import resolution_for_budget
    from videojev_hf.videojev_temporal import pair_timeline
    from videojev_hf.videojev_video import read_video

    torch.set_num_threads(2)
    began = time.monotonic()
    record, reference = read(folder / "input.json"), read(folder / "reference_cpu_complete.json")
    if (
        file_digest(folder / "input.json") != reference["files"]["input.json"]
        or file_digest(row["video_path"]) != row["media_sha256"]
    ):
        raise ValueError("Original input or video changed")
    processor = cpu_processor(spec["model"])
    sample = read_video(
        {"video_path": row["video_path"], "duration": row["duration"]},
        spec["fps"],
        max_frames=spec["max_frames"],
    )
    if (
        sample["sampled_duration"] != record["sampled_duration"]
        or sample["times"].tolist() != record["requested_times"]
        or sample["decoded_times"].tolist() != record["decoded_pts"]
        or tensor_digest(torch.from_numpy(sample["video"])) != record["raw_rgb_sha256"]
    ):
        raise ValueError("Original sampled RGB or true PTS did not reproduce")
    n, h, w, _ = sample["video"].shape
    resolution = resolution_for_budget(processor, n, h, w, spec["visual_tokens"])
    if resolution != record["resolution"]:
        raise ValueError("Resolution changed")
    native = processor.video_processor(
        videos=[sample["video"]],
        video_metadata=[VideoMetadata(total_num_frames=n, fps=sample["fps"], frames_indices=list(range(n)))],
        do_sample_frames=False,
        size={
            "shortest_edge": processor.video_processor.size["shortest_edge"],
            "longest_edge": n * resolution["max_frame_pixels"],
        },
        return_tensors="pt",
    )
    pixels = native["pixel_values_videos"]
    times, bounds = pair_timeline(sample["times"], sample["sampled_duration"])
    if (
        native["video_grid_thw"][0].tolist() != record["grid_thw"]
        or times.tolist() != record["score_times"]
        or bounds.tolist() != record["score_bounds"]
        or tensor_digest(pixels) != record["pixels_sha256"]
    ):
        raise ValueError("Processed pixels or time grid changed")
    np.save(folder / "pixels.npy", pixels.numpy(), allow_pickle=False)
    if file_digest(folder / "pixels.npy") != reference["files"]["pixels.npy"] or torch.cuda.is_initialized():
        raise ValueError("Pixel file differs or CUDA was initialized during CPU preparation")
    receipt = {
        "key": key,
        "files": {name: file_digest(folder / name) for name in ("input.json", "pixels.npy")},
        "cpu_seconds": time.monotonic() - began,
        "original_RGB_PTS_pixels_identical": True,
        "new_model_calls": 0,
        "gpu_allocations": 0,
    }
    write_json(folder / "cpu_complete.json", receipt)
    return receipt
