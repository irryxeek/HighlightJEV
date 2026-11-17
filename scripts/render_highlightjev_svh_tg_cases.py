"""Decode original sampled timestamps and clearly separated CPU-only review frames."""

import argparse
import hashlib
import os
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from highlightjev.campaign import read
from highlightjev.contracts import file_digest, write_json


def decode_at(path, relative_time):
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_count = 2
        first = next(container.decode(stream))
        origin = float(first.pts * first.time_base)
        absolute = relative_time + origin
        container.seek(int(max(0.0, absolute - 1.0) / stream.time_base), stream=stream, backward=True)
        before = None
        for frame in container.decode(stream):
            if frame.pts is None:
                continue
            t = float(frame.pts * frame.time_base) - origin
            if t >= relative_time:
                chosen = (
                    before
                    if before is not None and abs(before[0] - relative_time) <= abs(t - relative_time)
                    else (t, frame)
                )
                return chosen[1].to_ndarray(format="rgb24"), chosen[0], origin
            before = t, frame
        if before is None:
            raise ValueError("Cannot decode requested time")
        return before[1].to_ndarray(format="rgb24"), before[0], origin


def main(source, analysis):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only visual review")
    out = analysis / "visual_review"
    out.mkdir(exist_ok=False)
    spec, result = read(source / "scope.json"), read(analysis / "analysis.json")
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 19)
    small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 16)
    plans, observations, files = {}, [], []
    for selected in result["examples"]:
        key = selected["key"]
        case = read(analysis / "cases" / key / "audit.json")
        cells = case["native_cells"]
        indices = {"max_top": case["inspection_native_cells"]["max_top"]}
        indices["single_top"] = case["inspection_native_cells"]["single_top"]
        eligible = [c for c in cells if c["GT_positive_fraction"] >= 0.25]
        if eligible:
            indices["lost_positive_GT_ge25pct"] = max(
                eligible, key=lambda c: c["ranks"]["TG5_M2M4_mean"][0] - c["ranks"]["TG_single"][0]
            )["index"]
        promoted = [
            c for c in cells if c["GT_positive_fraction"] == 0 and c["ranks"]["TG5_M2M4_max"][0] <= 10
        ]
        if promoted:
            indices["promoted_unlabeled_top10"] = max(
                promoted, key=lambda c: c["ranks"]["TG_single"][0] - c["ranks"]["TG5_M2M4_max"][0]
            )["index"]
        roles = {}
        for role, index in indices.items():
            roles.setdefault(index, []).append(role)
        plans[key] = {
            "selection": selected,
            "native_cells": [{"index": i, "roles": v} for i, v in roles.items()],
            "posthoc_visual_review_not_independent_ground_truth": True,
        }
    write_json(out / "selection.json", plans)
    for key, plan in plans.items():
        row = next(r for r in spec["cases"] if r["key"] == key)
        stat = Path(row["video_path"]).stat()
        if stat.st_size != row["media_size"] or stat.st_mtime_ns != row["media_mtime_ns"]:
            raise ValueError("Source media metadata changed")
        record = read(source / "inputs" / key / "input.json")
        case = read(analysis / "cases" / key / "audit.json")
        sheet = Image.new("RGB", (1160, 80 + 415 * len(plan["native_cells"])), "white")
        draw = ImageDraw.Draw(sheet)
        draw.text(
            (12, 12),
            key + " | experiment sampled timestamps; original source frames",
            fill="#14334b",
            font=font,
        )
        draw.text(
            (12, 42),
            "GT = annotation overlap; ranks are among 256 native cells. No new experiment input.",
            fill="#536d7b",
            font=small,
        )
        for line, selection in enumerate(plan["native_cells"]):
            cell = case["native_cells"][selection["index"]]
            a, b = cell["interval"]
            y = 80 + 415 * line
            draw.text(
                (12, y),
                f"cell {cell['index']} | {a:.2f}-{b:.2f}s | GT positive {100 * cell['GT_positive_fraction']:.1f}% | "
                + ",".join(selection["roles"]),
                fill="#14334b",
                font=small,
            )
            ranks = {arm: v[0] for arm, v in cell["ranks"].items()}
            draw.text(
                (12, y + 25),
                "rank single/max/mean: "
                + "/".join(str(ranks[k]) for k in ("TG_single", "TG5_M2M4_max", "TG5_M2M4_mean"))
                + " | "
                + ", ".join(f"{d}={p:.3f}" for d, p in cell["dimensions"].items()),
                fill="#536d7b",
                font=small,
            )
            for col, index in enumerate(cell["sampled_frame_indices"][:2]):
                target = record["decoded_pts"][index]
                rgb, actual, origin = decode_at(row["video_path"], target)
                if abs(actual - target) > 1e-5:
                    raise ValueError("Review frame differs from stored original PTS")
                raw = out / f"{key}_frame{index:03d}.png"
                Image.fromarray(rgb).save(raw)
                image = Image.fromarray(rgb)
                image.thumbnail((560, 320))
                x = 12 + col * 580
                sheet.paste(image, (x, y + 55))
                draw.text(
                    (x, y + 380), f"Original frame #{index}, PTS={actual:.3f}s", fill="#14334b", font=small
                )
                observations.append(
                    {
                        "key": key,
                        "native_cell": cell["index"],
                        "original_frame_index": index,
                        "stored_relative_pts": target,
                        "decoded_relative_pts": actual,
                        "media_first_pts": origin,
                        "image_sha256": file_digest(raw),
                        "RGB_sha256": hashlib.sha256(rgb.tobytes()).hexdigest(),
                        "original_full_video_RGB_hash_recomputed": False,
                        "new_model_input": False,
                    }
                )
                files.append(raw)
        path = out / f"{key}_sampled_frames.png"
        sheet.save(path)
        files.append(path)
        print(key, path, flush=True)
    # One additional dense-source audit illustrates a short annotated interval
    # missed by the original sample. These frames were NOT supplied to TG.
    key = "svh_baseball_33"
    row = next(r for r in spec["cases"] if r["key"] == key)
    c = read(analysis / "cases" / key / "audit.json")
    miss = c["shortest_missed_positive_run"]
    targets = np.linspace(miss["start"] - 0.5, miss["end"] + 0.5, 8).tolist()
    sheet = Image.new("RGB", (1160, 760), "white")
    draw = ImageDraw.Draw(sheet)
    draw.text(
        (12, 10),
        f"{key}: GT {miss['start']}-{miss['end']}s | ADDITIONAL DENSE CPU REVIEW ONLY",
        font=font,
        fill="#ad4f21",
    )
    draw.text(
        (12, 40),
        "These frames were not model input. Zero original sampled frames inside this annotated interval.",
        font=small,
        fill="#536d7b",
    )
    for i, target in enumerate(targets):
        rgb, actual, origin = decode_at(row["video_path"], target)
        im = Image.fromarray(rgb)
        im.thumbnail((280, 280))
        x, y = 10 + (i % 4) * 290, 90 + (i // 4) * 330
        sheet.paste(im, (x, y))
        draw.text((x, y + 175), f"PTS {actual:.3f}s", font=small, fill="#14334b")
        observations.append(
            {
                "key": key,
                "dense_review_only": True,
                "target": target,
                "decoded_relative_pts": actual,
                "RGB_sha256": hashlib.sha256(rgb.tobytes()).hexdigest(),
                "new_model_input": False,
            }
        )
    p = out / f"{key}_missed_short_interval_dense_review.png"
    sheet.save(p)
    files.append(p)
    write_json(
        out / "receipt.json",
        {
            "new_model_calls": 0,
            "gpu_seconds": 0,
            "frames": observations,
            "review_kind": "Assistant visual examination, not independent human annotation",
            "decode_verification": "Exact stored relative PTS, unchanged media size/mtime; full512 RGB digest not recomputed",
            "files": {str(p.relative_to(out)): file_digest(p) for p in set(files)},
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--analysis", type=Path, required=True)
    args = parser.parse_args()
    main(args.source, args.analysis)
