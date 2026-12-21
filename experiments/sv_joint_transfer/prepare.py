"""Trace both detectors to a verified common set of source videos. No labels."""

import os
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter

from sv_joint_visible.fresh import cohort, folder
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.inference import observation, request
from highlightjev.joint_edit.scout import from_archive

EXP = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/joint_transfer_20261216_v1")
CURVES = EXP.parent / "sv_question_coverage"
INPUT = ROOT / "manifest.json"


def freeze():
    cases = []
    for extra in (False, True):
        for g in cohort(extra):
            source = dict(g, duration=min(g["duration"], g["eval_end"]))
            fresh = from_archive(source, CURVES, 6)
            previous = {x["core_start"]: x for x in g["events"]}
            certified = {
                e["id"]: previous[e["core_start"]] for e in fresh["events"] if e["core_start"] in previous
            }
            assert len(fresh["events"]) == 6
            pts = sorted(x["core_start"] for x in fresh["events"])
            assert (
                8 <= pts[0]
                and pts[-1] + 6 <= g["eval_end"]
                and min(b - a for a, b in zip(pts, pts[1:], strict=False)) >= 14
            )
            cases.append(dict(fresh, group=211 if extra else 64, shared=certified))
    assert (
        len({g["source_video_id"] for g in cases})
        == len({g["media_sha256"] for g in cases})
        == len(cases)
        == 275
    )
    summary = dict(
        games=len(cases),
        shared=sum(len(g["shared"]) for g in cases),
        events=6 * len(cases),
        sha256=digest(cases),
        protocol=file_digest(EXP / "protocol.md"),
    )
    save(INPUT, cases)
    save(EXP / "inputs.json", summary)
    print(summary, flush=True)


def manifest():
    rows = read(INPUT)
    info = read(EXP / "inputs.json")
    assert info["protocol"] == file_digest(EXP / "protocol.md") and digest(rows) == info["sha256"]
    return rows


def folder_for(g, e):
    if e["id"] in g["shared"]:
        return folder(g, e)
    return ROOT / "records" / g["vid"] / e["id"]


def checked(g, e):
    item = read(folder_for(g, e) / "frames.json")
    frames = item["frames"]
    anchor = g["shared"].get(e["id"], e)
    assert anchor["id"] == e["id"] and anchor["core_start"] == e["core_start"]
    assert item["sha256"] == digest([g["media_sha256"], anchor, frames])
    assert len(frames) == 14
    for j, f in enumerate(frames):
        start = e["core_start"] - 8 + j
        assert start <= f["pts"] < start + 1 and file_digest(f["path"]) == f["sha256"]
    assert len(request(g, e, frames)["questions"]) == 5
    return item


def capture(pair):
    g, e = pair
    file = folder_for(g, e) / "frames.json"
    assert Path(g["video_path"]).stat().st_size == g["media_size"]
    if not file.exists():
        if e["id"] in g["shared"]:
            raise FileNotFoundError(file)
        start = perf_counter()
        frames = observation(g, e, file.parent / "frames", 1)
        seconds = perf_counter() - start
        save(file, dict(sha256=digest([g["media_sha256"], e, frames]), frames=frames, decode_s=seconds))
    return checked(g, e)["sha256"]


def all_frames(workers):
    start = perf_counter()
    pairs = [(g, e) for g in manifest() for e in g["events"]]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        hashes = []
        for i, sig in enumerate(pool.map(capture, pairs), 1):
            hashes.append(sig)
            if i % 24 == 0 or i == len(pairs):
                print(i, len(pairs), round(perf_counter() - start, 2), flush=True)
    save(EXP / "images.json", dict(total=len(hashes) * 14, events=len(hashes), sha256=digest(hashes)))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=["freeze", "frames"])
    cli.add_argument("--workers", type=int, default=8)
    opts = cli.parse_args()
    if opts.action == "freeze":
        freeze()
    else:
        all_frames(opts.workers)
