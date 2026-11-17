"""View saved sampling timestamps only; reuse earlier source frames where available."""

import argparse
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from render_highlightjev_svh_tg_cases import decode_at

from highlightjev.campaign import read
from highlightjev.contracts import file_digest, write_json


def main(root, analysis):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only frame review")
    out = analysis / "visual_review"
    out.mkdir(exist_ok=False)
    prior = Path("/home/linyifei/MERIT/docs/artifacts/highlightjev_svh_tg_diagnosis_2026-11-15/visual_review")
    old_receipt = read(prior / "receipt.json")
    selected = {"svh_ice_hockey_38": [80, 119], "svh_baseball_33": [124, 28], "svh_soccer_2": [35, 207]}
    for key in ("svh_ice_hockey_10", "svh_ice_hockey_7"):
        case = read(analysis / "cases" / key / "audit.json")
        selected[key] = list(dict.fromkeys(case["inspection"].values()))
    write_json(
        out / "selection.json",
        {
            "cells": selected,
            "policy": "Revisit old failure cells and inspect deterministic new worst/best case cells",
            "posthoc_visual_examples": True,
            "new_model_calls": 0,
        },
    )
    spec = read(root / "scope.json")
    records = []
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 17)
    small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
    for key, indices in selected.items():
        row = next(r for r in spec["cases"] if r["key"] == key)
        stat = Path(row["video_path"]).stat()
        if stat.st_size != row["media_size"] or stat.st_mtime_ns != row["media_mtime_ns"]:
            raise ValueError("Source video metadata changed")
        case = read(analysis / "cases" / key / "audit.json")
        inp = read(root / "inputs" / key / "input.json")
        sheet = Image.new("RGB", (1160, 70 + 420 * len(indices)), "white")
        draw = ImageDraw.Draw(sheet)
        draw.text(
            (12, 12),
            key + " | sport-conditioned output | original sampled timestamps",
            fill="#14334b",
            font=font,
        )
        draw.text(
            (12, 40),
            "Ranks among 256 native cells; source-resolution review, not the processed model tensor.",
            fill="#536d7b",
            font=small,
        )
        for line, i in enumerate(indices):
            cell, y = case["native_cells"][i], 70 + line * 420
            a, b = cell["interval"]
            draw.text(
                (12, y),
                f"cell {i} | {a:.2f}-{b:.2f}s | GT overlap {100 * cell['GT_positive_fraction']:.1f}%",
                fill="#14334b",
                font=font,
            )
            ranks = "/".join(
                str(cell["ranks"][arm][0])
                for arm in ("TG_single", "TG5_M2M4_mean", "TG5_sport_max", "TG5_sport_mean")
            )
            dims = ", ".join(f"{d}={p:.3f}" for d, p in cell["dimensions"].items())
            draw.text(
                (12, y + 24),
                "Rank single/old mean/new max/new mean: " + ranks + " | " + dims,
                fill="#536d7b",
                font=small,
            )
            for col, j in enumerate(cell["sampled_frame_indices"][:2]):
                name = f"{key}_frame{j:03d}.png"
                previous = prior / name
                target = inp["decoded_pts"][j]
                if previous.exists():
                    if file_digest(previous) != old_receipt["files"][name]:
                        raise ValueError("Previously reviewed frame changed")
                    original = Image.open(previous).convert("RGB")
                    actual = next(
                        x["decoded_relative_pts"]
                        for x in old_receipt["frames"]
                        if x.get("key") == key and x.get("original_frame_index") == j
                    )
                    reused = True
                else:
                    rgb, actual, _ = decode_at(row["video_path"], target)
                    original = Image.fromarray(rgb)
                    reused = False
                if actual != target:
                    raise ValueError("Different source timestamp")
                path = out / name
                original.save(path)
                preview = original.copy()
                preview.thumbnail((560, 320))
                x = 12 + col * 580
                sheet.paste(preview, (x, y + 55))
                draw.text((x, y + 382), f"Frame #{j}, PTS={actual:.3f}s", fill="#14334b", font=small)
                records.append(
                    {
                        "key": key,
                        "native_cell": i,
                        "frame_index": j,
                        "PTS": actual,
                        "reused_previous_frame": reused,
                        "source_png_sha256": file_digest(path),
                        "new_model_input": False,
                    }
                )
        target = out / f"{key}.png"
        sheet.save(target)
        print(target, flush=True)
    write_json(
        out / "receipt.json",
        {
            "frames": records,
            "new_model_calls": 0,
            "gpu_seconds": 0,
            "reviewer": "Assistant; not independent human annotation",
            "files": {p.name: file_digest(p) for p in out.glob("*.png")},
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--analysis", type=Path, required=True)
    args = parser.parse_args()
    main(args.root, args.analysis)
