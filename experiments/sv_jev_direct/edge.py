"""Freeze the ten historical source-edge exclusions using 50A_DC and no annotations."""

import csv
from pathlib import Path

import numpy as np
from sv_joint_transfer.prepare import CURVES, manifest
from sv_joint_visible.base import FOLDER, MANIFEST
from sv_joint_visible.replay import save
from svh_montage32_prepare import DATA, ROSTER, inputs

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.inference import observation, request
from highlightjev.joint_edit.protocol import MANIFEST_SHA
from highlightjev.joint_edit.scout import from_archive

ROOT = DATA / "jev_direct_20261219_v1" / "edge"
EXCLUSIONS = FOLDER / "remaining_set.json"
SOURCE = ROOT / "manifest.json"
SEAL = ROOT / "seal.json"
SET_SHA = "48c40db40eb34c60f6cb9b60f3e84a27d31398e9ff92001d61f8af1806868db7"
ROSTER_SHA = "0e4851a7410295632265f5376a250a330eda4c1b49ebe3ea3cdc4877e110fa50"


def _games():
    if (file_digest(MANIFEST), file_digest(EXCLUSIONS), file_digest(ROSTER)) != (
        MANIFEST_SHA,
        SET_SHA,
        ROSTER_SHA,
    ):
        raise ValueError("Changed source roster")
    prior = manifest() + read(MANIFEST)["games"]
    source_ids = {g["source_video_id"] for g in prior}
    media_ids = {g["media_sha256"] for g in prior}
    history = {
        r["key"]: r for r in read(DATA / "svh_m2_anchor_event_full201_20261130_v1/scope.json")["cases"]
    }
    with ROSTER.open() as f:
        meta = {r["vid"]: r for r in csv.DictReader(f)}
    cases = []
    for excluded in read(EXCLUSIONS)["excluded"]:
        if excluded["reason"] != "source_edge":
            raise ValueError("Unexpected exclusion reason")
        vid = excluded["vid"]
        row = meta[vid]
        info = inputs(vid, history)[0]
        sid, sha = info["source_video_id"], info["media_sha256"]
        if sid != row["youtube_id"] or sid in source_ids or sha in media_ids:
            raise ValueError(f"Source mismatch or repeated video {vid}")
        if Path(info["video_path"]).stat().st_size != info["media_size"]:
            raise ValueError(f"Media size changed for {vid}")
        source_ids.add(sid)
        media_ids.add(sha)
        with np.load(CURVES / "predictions" / f"{vid}.npz", allow_pickle=False) as archive:
            grid_end = 2 * len(archive["50A_DC"])
        end = min(info["duration"], grid_end, float(row["official_end"]) - float(row["official_start"]))
        game = dict(
            vid=vid,
            sport=row["sport"],
            group="edge",
            source_video_id=sid,
            media_sha256=sha,
            media_size=info["media_size"],
            video_path=info["video_path"],
            duration=end,
            eval_end=end,
            shared={},
            events=[],
        )
        # The same peak detector and 14-second separation as the historical 275 games.
        case = from_archive(game, CURVES, 6)
        times = sorted(e["core_start"] for e in case["events"])
        if (
            len(times) != 6
            or times[0] < 8
            or times[-1] + 6 > end
            or any(b - a < 14 for a, b in zip(times, times[1:], strict=False))
        ):
            raise ValueError(f"Invalid or overlapping proposals for {vid}")
        cases.append(case)
    if len(cases) != 10:
        raise ValueError("Expected exactly ten source-edge cases")
    return cases


def _path(game, event):
    if event not in game["events"][:3] or game["group"] != "edge":
        raise ValueError("Only the first three edge anchors may use this cache")
    return ROOT / "records" / game["vid"] / event["id"] / "frames.json"


def checked_edge(game, event):
    path = _path(game, event)
    item = read(path)
    frames = item["frames"]
    if len(frames) != 14 or item["sha256"] != digest([game["media_sha256"], event, frames]):
        raise ValueError(f"Invalid edge frame manifest {path}")
    for i, frame in enumerate(frames):
        start = event["core_start"] - 8 + i
        if not start <= frame["pts"] < start + 1 or file_digest(frame["path"]) != frame["sha256"]:
            raise ValueError(f"Changed frame or invalid PTS in {path}")
    if len(request(game, event, frames)["questions"]) != 5:
        raise ValueError("Incomplete observation")
    return item


def _seal(cases):
    signatures = [checked_edge(g, e)["sha256"] for g in cases for e in g["events"][:3]]
    return dict(
        games=len(cases),
        events=len(signatures),
        frames=14 * len(signatures),
        labels_read=False,
        manifest=digest(cases),
        images=digest(signatures),
        roster=ROSTER_SHA,
        exclusions=SET_SHA,
        curve="50A_DC",
    )


def get_games():
    """Read and verify the sealed rank-ordered proposals and the top-three observations."""
    cases = read(SOURCE)
    if len(cases) != 10 or read(SEAL) != _seal(cases):
        raise ValueError("Edge seal mismatch")
    return cases


def prepare():
    import av

    if av.__version__ != "16.0.1":
        raise RuntimeError("Use the original PyAV 16.0.1 decoder")
    cases = _games()
    save(SOURCE, cases)
    for game in cases:
        for event in game["events"][:3]:
            path = _path(game, event)
            if not path.exists():
                frames = observation(game, event, path.parent / "frames", 1)
                save(path, dict(frames=frames, sha256=digest([game["media_sha256"], event, frames])))
            checked_edge(game, event)
        print(game["vid"], "verified", flush=True)
    save(SEAL, _seal(cases))
    print(read(SEAL))


if __name__ == "__main__":
    prepare()
