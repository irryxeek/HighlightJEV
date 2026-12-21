"""Prepare a source-separated editing replication without consulting annotations."""

import csv
import gzip
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from svh_montage32_prepare import DATA, RELEASE, ROSTER, event_options, inputs

from highlightjev.campaign import atomic, read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.inference import observation, request
from highlightjev.joint_edit.protocol import MANIFEST_SHA

from .base import FOLDER, MANIFEST, RUN
from .replay import save

SALT = "joint-visible-holdout-1216-v1"
ROOT = RUN / "replicate"
FIXED = ROOT / "anchors.json"
OLD_SHA = "15f7a6567a45585fad35c901ecda1cec21abc451a678c27f19aa9db589c63154"


def freeze(remaining=False):
    assert file_digest(RELEASE) == OLD_SHA and file_digest(MANIFEST) == MANIFEST_SHA
    with gzip.open(RELEASE) as f:
        curves = {r["vid"]: r["pred_saliency_scores"] for r in json.load(f)}
    meta = read(DATA / "svh_m2_anchor_event_full201_20261130_v1/scope.json")
    history = {r["key"]: r for r in meta["cases"]}
    with ROSTER.open() as f:
        roster = [r for r in csv.DictReader(f) if r["vid"] in curves]
    assert len(roster) == len(curves) == 318
    old = read(MANIFEST)["games"]
    if remaining:
        old = old + cohort()
    exclude = {g["source_video_id"] for g in old}
    exclude_hash = {g["media_sha256"] for g in old}
    taken = set()
    rejected = []
    picked = []
    for sport in sorted({r["sport"] for r in roster}):
        pool = sorted(
            (r for r in roster if r["sport"] == sport and r["youtube_id"] not in exclude),
            key=lambda r: digest([SALT, r["youtube_id"], r["vid"]]),
        )
        count = 0
        for row in pool:
            vid = row["vid"]
            try:
                info, grid, events, _, f = inputs(vid, history)
                assert info["source_video_id"] == row["youtube_id"]
                d = info["duration"]
                assert len(grid) == 256 and len(events) == 6
                events = sorted(
                    [event_options(e, grid, curves[vid], d) for e in events],
                    key=lambda e: (-e["score"], e["core_start"], e["id"]),
                )
                for j, e in enumerate(events, 1):
                    e["rank"] = j
                end = min(d, 2 * len(curves[vid]), float(row["official_end"]) - float(row["official_start"]))
                cue = sorted(e["core_start"] for e in events)
                too_close = any(b - a < 14 for a, b in zip(cue, cue[1:], strict=False))
                source = info["source_video_id"]
                sha = info["media_sha256"]
                if source in taken or sha in exclude_hash:
                    reason = "duplicate"
                elif cue[0] < 8 or cue[-1] + 6 > end:
                    reason = "source_edge"
                elif too_close:
                    reason = "overlap"
                elif Path(info["video_path"]).stat().st_size != info["media_size"]:
                    reason = "media_size"
                else:
                    reason = None
            except FileNotFoundError:
                reason = "missing_file"
            if reason:
                rejected.append(dict(vid=vid, reason=reason))
                continue
            picked.append(
                dict(
                    vid=vid,
                    sport=sport,
                    source_video_id=source,
                    media_sha256=sha,
                    media_size=info["media_size"],
                    video_path=info["video_path"],
                    duration=d,
                    eval_end=end,
                    events=events,
                    archive=file_digest(f),
                )
            )
            taken.add(source)
            exclude_hash.add(sha)
            count += 1
            if not remaining and count == 8:
                break
        if not remaining:
            assert count == 8
    assert not taken & exclude and len(taken) == len(picked)
    if not remaining:
        assert len(picked) == 64
    manifest = dict(
        salt=SALT,
        games=picked,
        excluded=rejected,
        labels_read=False,
        prior_manifest=MANIFEST_SHA,
        release=OLD_SHA,
    )
    if remaining:
        manifest["excluded_previous"] = read(FOLDER / "replication_set.json")["sha256"]
        manifest["previous_vids"] = sorted(r["vid"] for r in roster if r["youtube_id"] in exclude)
        assert len(manifest["previous_vids"]) + len(picked) + len(rejected) == 318
    save(ROOT / "remaining_anchors.json" if remaining else FIXED, manifest)
    seal = dict(
        sha256=digest(manifest),
        excluded=rejected,
        vids=[g["vid"] for g in picked],
        sports=Counter(g["sport"] for g in picked),
    )
    save(FOLDER / ("remaining_set.json" if remaining else "replication_set.json"), seal)
    print(seal)


def cohort(remaining=False):
    m = read(ROOT / "remaining_anchors.json" if remaining else FIXED)
    if (
        digest(m) != read(FOLDER / ("remaining_set.json" if remaining else "replication_set.json"))["sha256"]
        or m["labels_read"]
    ):
        raise ValueError("Roster changed")
    return m["games"]


def folder(g, e):
    return ROOT / "records" / g["vid"] / e["id"]


def capture(x):
    g, e = x
    dst = folder(g, e) / "frames.json"
    if dst.exists():
        return dst
    if Path(g["video_path"]).stat().st_size != g["media_size"]:
        raise ValueError("Original source mismatch")
    frames = observation(g, e, dst.parent / "frames", 1)
    assert len(frames) == 14 and len({a["pts"] for a in frames}) == 14
    req = request(g, e, frames)
    assert len(req["questions"]) == 5
    atomic(dst, dict(sha256=digest([g["media_sha256"], e, frames]), frames=frames))
    return dst


if __name__ == "__main__":
    import sys

    if sys.argv[1] == "freeze":
        freeze("--remaining" in sys.argv)
    elif sys.argv[1] == "frames":
        with ProcessPoolExecutor(max_workers=8 if "--remaining" in sys.argv else 5) as pool:
            for i, p in enumerate(
                pool.map(capture, [(g, e) for g in cohort("--remaining" in sys.argv) for e in g["events"]]), 1
            ):
                if i % 12 == 0:
                    print(i, p.parent.name, flush=True)
    else:
        raise SystemExit("Use freeze or frames")
