"""Review selected old frames; never change model inputs or invoke inference."""

import argparse
import os
import textwrap
from pathlib import Path

import numpy as np

from highlightjev.campaign import read
from highlightjev.contracts import DIMENSIONS, file_digest, write_json

PROFILES = {
    "qv_3359": [13, 32, 33],
    "qv_7803": [16, 18, 21],
    "mrhisum_video_6643": [17, 31, 3, 23],
    "mrhisum_video_28366": [24, 27, 29],
    "mrhisum_video_20977": [8, 10],
}


def main(source, analysis):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only frame review required")
    import torch
    from PIL import Image, ImageDraw, ImageFont

    from highlightjev.official import add_vendor, tensor_digest

    torch.set_num_threads(2)
    spec, result = read(source / "scope.json"), read(analysis / "results.json")
    add_vendor(spec["vendor"])
    from videojev_hf.videojev_video import read_video

    out = analysis / "visual_review"
    out.mkdir(exist_ok=False)
    write_json(
        out / "selection.json",
        {
            "profiles": PROFILES,
            "policy": "Posthoc inspection of selected examples: top locations and positive/negative ranking regressions. Includes greatest weighting improvement.",
            "all_40_retained_for_metrics": True,
            "new_model_calls": 0,
        },
    )
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 17)
    frames, files = [], {}
    for key, indices in PROFILES.items():
        row = next(r for r in spec["cases"] if r["key"] == key)
        record = read(source / "inputs" / key / "input.json")
        if file_digest(row["video_path"]) != row["media_sha256"]:
            raise ValueError("Video bytes changed")
        sample = read_video(
            {"video_path": row["video_path"], "duration": row["duration"]},
            spec["fps"],
            max_frames=spec["max_frames"],
        )
        if (
            tensor_digest(torch.from_numpy(sample["video"])) != record["raw_rgb_sha256"]
            or sample["decoded_times"].tolist() != record["decoded_pts"]
        ):
            raise ValueError("Original RGB/PTS not reproduced")
        e = result["illustrations"][key]
        title = [key + " | old sampled frames | no model calls", *textwrap.wrap(row["query"], 120)]
        top = 35 + 25 * len(title)
        sheet = Image.new("RGB", (1200, top + 310 * len(indices)), "white")
        draw = ImageDraw.Draw(sheet)
        for j, line in enumerate(title):
            draw.text((10, 8 + 25 * j), line, font=font, fill="#19364a")
        for j, cell in enumerate(indices):
            a, b = e["times"][cell]
            y = top + 310 * j
            target = e["raw_labels"][cell]
            gt = str(target) if isinstance(target, list) else f"{target:.4f}"
            ranks = " | ".join(
                f"{name} rank={e['ranks'][arm][cell]}"
                for name, arm in (
                    ("single", "TG_single"),
                    ("mean", "TG5_M2M4_mean"),
                    ("weighted", "TG5_context_weighted"),
                )
            )
            draw.text((10, y), f"{a}-{b}s | GT={gt} | {ranks}", font=font, fill="#19364a")
            draw.text(
                (10, y + 25),
                " / ".join(f"{d}={e['scores'][d][cell]:.4f}" for d in DIMENSIONS),
                font=font,
                fill="#536b7c",
            )
            for col, t in enumerate((a + 0.25, (a + b) / 2, b - 0.25)):
                index = int(np.argmin(abs(sample["times"] - t)))
                frame = Image.fromarray(sample["video"][index])
                frame.thumbnail((390, 225))
                x = 5 + 400 * col
                sheet.paste(frame, (x, y + 55))
                draw.text(
                    (x, y + 282),
                    f"old frame {index}, PTS={sample['decoded_times'][index]:.3f}s",
                    font=font,
                    fill="#19364a",
                )
                frames.append(
                    {
                        "key": key,
                        "cell": cell,
                        "old_frame_index": index,
                        "PTS": float(sample["decoded_times"][index]),
                        "original_RGB_sha256": record["raw_rgb_sha256"],
                    }
                )
        dest = out / (key + ".png")
        sheet.save(dest)
        files[dest.name] = file_digest(dest)
        print(key, "done", flush=True)
    assert not torch.cuda.is_initialized()
    write_json(
        out / "receipt.json",
        {
            "frames": frames,
            "files": files,
            "RGB_and_PTS_verified": True,
            "new_model_calls": 0,
            "gpu_seconds": 0,
            "cuda_initialized": False,
            "reviewer": "assistant; not independent human annotation",
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--analysis", type=Path, required=True)
    args = parser.parse_args()
    main(args.source, args.analysis)
