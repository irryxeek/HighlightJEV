"""E1: run the frozen 24-game, equal-time edit comparison without access to annotations."""

import argparse
from pathlib import Path

from ..campaign import atomic, read
from ..contracts import file_digest
from .protocol import MANIFEST_SHA, cuts


def games(manifest, split="eval"):
    if file_digest(manifest) != MANIFEST_SHA:
        raise ValueError("Use the frozen SV montage32 manifest for E1")
    selected = [g for g in read(manifest)["games"] if g["split"] == split]
    if len(selected) != {"eval": 24, "debug": 8}[split] or any(len(g["events"]) != 6 for g in selected):
        raise ValueError("Unexpected sample count")
    return selected


def pairs(manifest):
    eligible, excluded = [], []
    for g in games(manifest):
        for e in g["events"]:
            versions = cuts(e["core_start"], g["duration"])
            if {"early", "late"} <= versions.keys():
                eligible.append((g, e))
            else:
                excluded.append(
                    {
                        "vid": g["vid"],
                        "event": e["id"],
                        "t": e["core_start"],
                        "duration": g["duration"],
                        "reason": "missing full 10s pair at media end",
                    }
                )
    return eligible, excluded


def run():
    from .inference import LocalValen

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if not 0 <= args.shard < args.workers:
        parser.error("shard must be in [0, workers)")
    engine = LocalValen(args.device)
    eligible, _ = pairs(args.manifest)
    for g, event in eligible[args.shard :: args.workers]:
        if Path(g["video_path"]).stat().st_size != g["media_size"]:
            raise ValueError("Source length mismatch")
        engine.decide(g, event, args.out)
    atomic(
        args.out / f"e1_{args.shard}_of_{args.workers}.json",
        {
            "completed": len(eligible[args.shard :: args.workers]),
            "manifest": MANIFEST_SHA,
            "labels_read": False,
        },
    )


if __name__ == "__main__":
    run()
