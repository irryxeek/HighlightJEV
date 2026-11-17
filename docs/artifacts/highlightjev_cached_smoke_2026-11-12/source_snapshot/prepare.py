"""CPU-only media/processor preparation and bounded-run source freeze."""

import argparse
import json
import subprocess
from dataclasses import asdict
from pathlib import Path

from .contracts import DIMENSIONS, MODEL_REVISION, UPSTREAM_COMMIT, digest, file_digest, windows, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .pipeline import PipelineConfig
from .prompts import prompt_digest, score_question


def source_manifest():
    return {str(p.resolve()): file_digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))}


def prepare(args):
    import numpy as np
    import torch
    from transformers.video_utils import VideoMetadata

    add_vendor(args.vendor)
    from timejev.vision import resolution_for_budget
    from videojev_hf.videojev_temporal import pair_timeline
    from videojev_hf.videojev_video import read_video

    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    model = Path(args.model).resolve()
    # No weights are loaded: hash raw checkpoint files and initialize only the processor.
    manifest = {p.name: file_digest(p) for p in sorted(model.iterdir()) if p.is_file()}
    write_json(output / "model_manifest.json", manifest)
    processor = load_processor(model)
    media = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", args.video], text=True))
    duration = float(media["format"]["duration"])
    sample = read_video({"video_path": str(Path(args.video).resolve()), "duration": duration},
                        args.fps, max_frames=args.max_frames)
    n, h, w, _ = sample["video"].shape
    resolution = resolution_for_budget(processor, n, h, w, args.visual_tokens)
    metadata = VideoMetadata(total_num_frames=n, fps=sample["fps"], frames_indices=list(range(n)))
    native = processor.video_processor(videos=[sample["video"]], video_metadata=[metadata],
        do_sample_frames=False, size={"shortest_edge": processor.video_processor.size["shortest_edge"],
                                    "longest_edge": n * resolution["max_frame_pixels"]}, return_tensors="pt")
    pixels = native["pixel_values_videos"]
    grid = native["video_grid_thw"][0].tolist()
    times, bounds = pair_timeline(sample["times"], sample["sampled_duration"])
    drift = float(np.max(np.abs(sample["times"] - sample["decoded_times"])))
    if drift > args.max_pts_drift:
        raise ValueError(f"Decoded PTS drift {drift} exceeds the frozen tolerance")
    record = {"video_path": str(Path(args.video).resolve()), "video_sha256": file_digest(args.video),
              "frames": n, "fps": sample["fps"], "requested_fps": args.fps,
              "sampling_mode": sample["sampling_mode"], "grid_thw": grid, "tokens": int(np.prod(grid)) // 4,
              "score_times": times.tolist(), "score_bounds": bounds.tolist(),
              "sampled_duration": sample["sampled_duration"], "media_duration": sample["media_duration"],
              "requested_times": sample["times"].tolist(), "decoded_pts": sample["decoded_times"].tolist(),
              "max_pts_drift_seconds": drift, "prefix_time_policy": "official nominal sampling pair midpoints",
              "raw_rgb_sha256": tensor_digest(torch.from_numpy(sample["video"])),
              "pixels_sha256": tensor_digest(pixels), "resolution": resolution,
              "model_manifest_sha256": digest(manifest)}
    # Pure array storage; never unpickle externally supplied artifacts.
    np.save(output / "pixels.npy", pixels.numpy(), allow_pickle=False)
    write_json(output / "input.json", record)
    config = PipelineConfig(window_seconds=args.window_seconds)
    questions = [score_question(t, d) for t in windows(sample["sampled_duration"], config.window_seconds)
                 for d in DIMENSIONS]
    audits = []
    for question in questions:
        batch = make_batch(processor, record, question, args.context)
        audits.append({"id": question["id"], "tokens": batch["input_ids"].shape[1],
                       "input_ids_sha256": tensor_digest(batch["input_ids"])})
    # L2: at most M merge questions and five questions per newly merged event.
    n_windows = len(questions) // 5
    question_upper_bound = len(questions) + 2
    if args.level >= 2:
        question_upper_bound += min(config.max_merge_questions, n_windows - 1) + 5 * (n_windows // 2)
    if args.level >= 3:
        question_upper_bound += 2 * config.max_comparison_pairs
    if question_upper_bound > args.max_attempts:
        raise ValueError(f"Worst-case {question_upper_bound} questions exceeds the attempt cap")
    write_json(output / "l1_questions.json", questions)
    write_json(output / "l1_input_contract.json", audits)
    plan = {"protocol": "highlightjev_official_cached_smoke_v1", "scope": "functional, not benchmark accuracy",
            "vendor": str(Path(args.vendor).resolve()), "upstream_commit": UPSTREAM_COMMIT,
            "model": str(model), "model_revision": MODEL_REVISION, "level": args.level,
            "context": args.context, "pipeline": asdict(config), "prompt_sha256": prompt_digest(),
            "input_sha256": file_digest(output / "input.json"), "pixels_file_sha256": file_digest(output / "pixels.npy"),
            "model_manifest_sha256": digest(manifest), "source_files": source_manifest(),
            "budget_seconds": args.budget_seconds, "max_attempts": args.max_attempts,
            "max_logical_input_tokens": args.max_tokens, "max_worker_seconds": args.max_seconds,
            "max_worker_starts": 1, "max_retries": 0, "worst_case_questions": question_upper_bound,
            "execution_authorized": True, "authorization": "User requested implementation and pipeline bring-up",
            "budget_owner": "independent implementation functional smoke; no historical experiment allowance",
            "stop_on": ["technical failure", "context overflow", "invalid probabilities", "budget exhaustion",
                        "cached-repeat max error > 1e-5", "cached-versus-fresh max error > 0.01"],
            "dense_export": "L1 overlap weighted 2s; unknown/technical missing uses -1 sentinel with masks",
            "l2_l3_dense_export": "not implemented; interval and budget outputs only"}
    write_json(output / "protocol.json", plan)
    write_json(output / "cpu_prepared.json", {"protocol_sha256": file_digest(output / "protocol.json"),
        "l1_questions": len(questions), "max_l1_tokens": max(x["tokens"] for x in audits),
        "new_model_calls": 0, "weights_loaded": False, "gpu_allocations": 0})
    print(json.dumps({"prepared": str(output), "questions": len(questions), "worst_case": question_upper_bound}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("vendor", "model", "video", "output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--fps", type=float, default=2.0)
    parser.add_argument("--max-frames", type=int, default=64)
    parser.add_argument("--visual-tokens", type=int, default=4096)
    parser.add_argument("--context", type=int, default=8192)
    parser.add_argument("--max-pts-drift", type=float, default=0.25)
    parser.add_argument("--window-seconds", type=float, default=3.0)
    parser.add_argument("--budget-seconds", type=float, default=5.0)
    parser.add_argument("--level", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--max-attempts", type=int, default=40)
    parser.add_argument("--max-tokens", type=int, default=327680)
    parser.add_argument("--max-seconds", type=int, default=900)
    prepare(parser.parse_args())


if __name__ == "__main__":
    main()
