"""Read existing HighlightJEV detections or propose time anchors from one local match."""

import json
import math
import subprocess
from pathlib import Path

import numpy as np

from ..campaign import atomic, read
from ..contracts import digest, file_digest
from ..valen_flow_backend import decoded_frames
from ..valen_score import MODEL_REVISION

SEAL_SHA = "e2b7eeaae46208ab9b8450b675288479224edef82be6a079637b47a7a17ab727"


def peaks(scores, duration, count, *, separation=14):
    """Take peaks on the two-second grid, leaving space for the four complete alternative cuts."""
    x = np.asarray(scores, dtype=float)
    if (
        x.ndim != 1
        or not np.isfinite(x).all()
        or count < 1
        or separation < 2
        or len(x) not in (math.floor(duration / 2), math.ceil(duration / 2))
    ):
        raise ValueError("Invalid two-second curve, duration or candidate count")
    valid = [i for i in range(len(x)) if 8 <= 2 * i <= duration - 6]
    order = sorted(valid, key=lambda i: (-x[i], i))
    selected = []
    for i in order:
        if all(abs(2 * i - t) >= separation for t in selected):
            selected.append(2 * i)
        if len(selected) >= count:
            break
    return selected


def events(anchors):
    return [
        {"id": f"core_{t}", "core_start": t, "core_end": t + 2, "rank": i} for i, t in enumerate(anchors, 1)
    ]


def from_archive(game, directory, count):
    """Bind upstream timeline, source and sport. Do not use scores as edit utilities."""
    directory = Path(directory)
    seal = directory / "seal.json"
    if file_digest(seal) != SEAL_SHA or read(seal)["labels"] is not False:
        raise ValueError("Use the sealed sv_question_coverage predictions")
    info = read(seal)["files"][game["vid"]]
    path = directory / "predictions" / (game["vid"] + ".npz")
    if (
        info["source"] != game["source_video_id"]
        or game["sport"] != info["sport"]
        or file_digest(path) != info["sha"]
    ):
        raise ValueError("Timeline/source mismatch")
    with np.load(path, allow_pickle=False) as curves:
        times = peaks(curves["50A_DC"], game["duration"], count)
    prior = {e["core_start"]: e["id"] for e in game["events"]}
    choices = events(times)
    for item in choices:
        item["id"] = prior.get(item["core_start"], item["id"])
    return {
        **game,
        "events": choices,
        "scout": {"curve": "50A_DC", "sha256": info["sha"], "max_events": count, "gap_s": 14},
    }


def raw_game(path, sport):
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Specify a local video file")
    info = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-of",
                "json",
                "-show_entries",
                "stream=codec_type,duration:format=duration",
                str(path),
            ],
            timeout=60,
        )
    )
    streams = info["streams"]
    video = next((s for s in streams if s["codec_type"] == "video"), None)
    if not video:
        raise ValueError("Source does not contain a video stream")
    duration = float(video.get("duration") or info["format"].get("duration", 0))
    if not math.isfinite(duration) or duration < 14:
        raise ValueError("The raw scout requires at least 14 s of video")
    sha = file_digest(path)
    return {
        "vid": "input_" + digest([sha, sport])[:16],
        "video_path": str(path),
        "sport": sport,
        "media_sha256": sha,
        "duration": duration,
        "audio": any(s["codec_type"] == "audio" for s in streams),
    }


def proposals(game, count):
    """Cheap preselection only. No claims of equivalence to the archived detector."""
    n = int(game["duration"] // 2)
    if game["audio"]:
        pcm = subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-threads",
                "1",
                "-i",
                game["video_path"],
                "-map",
                "0:a:0",
                "-vn",
                "-af",
                "aresample=2000:async=1:first_pts=0",
                "-ac",
                "1",
                "-ar",
                "2000",
                "-f",
                "s16le",
                "-",
            ],
            timeout=1800,
        )
        x = np.frombuffer(pcm, dtype="<i2", count=min(len(pcm) // 2, n * 4000)).astype(np.float32)
        rms = np.sqrt(np.mean(np.pad(x, (0, n * 4000 - len(x))).reshape(n, 4000) ** 2, axis=1))
        if rms.max() > 1 and np.ptp(rms) > 1:
            strength = rms + np.maximum(0, np.diff(rms, prepend=rms[0]))
            return "audio", peaks(strength, game["duration"], count)
    # Avoid giving every slot to the opening credits on silent or constant audio.
    valid = np.arange(8, int(game["duration"]) - 5, 2)
    anchors = np.array_split(valid, min(count, len(valid)))
    return "uniform", [int(row[len(row) // 2]) for row in anchors]


def scout_request(sport, times, frames):
    if not times or len(frames) != 3 * len(times) or sorted(set(times)) != times:
        raise ValueError("Expected three frames for each unique chronological proposal")
    content = [{"type": "text", "text": f"Sport: {sport}. Each numbered play has three sampled frames."}]
    qs = {}
    for i, t in enumerate(times, 1):
        group = frames[3 * (i - 1) : 3 * i]
        content.append({"type": "text", "text": f"Play {i} near {t}s."})
        content.extend({"type": "image_url", "image_url": {"url": f["path"]}} for f in group)
        qs[str(t)] = {
            "type": "choice",
            "instructions": f"Does play {i} warrant a closer look for a decisive action or result?",
            "criteria": {"select": "Yes, a possible highlight.", "skip": "No, routine or unrelated."},
        }
    return {"state": {"messages": [{"role": "user", "content": content}]}, "questions": qs}


def shortlist(times, answers, count):
    if list(answers) != [str(t) for t in times]:
        raise ValueError("Missing or disordered scout replies")
    for item in answers.values():
        prob = item["probabilities"]
        if (
            set(prob) != {"select", "skip"}
            or not all(0 <= v <= 1 for v in prob.values())
            or abs(sum(prob.values()) - 1) > 1e-6
        ):
            raise ValueError("Invalid scout probability")
    return events(sorted(times, key=lambda t: (-answers[str(t)]["probabilities"]["select"], t))[:count])


def raw_scout(game, count, engine, root):
    """One more shared Valen state for a fresh, unindexed video."""
    if not 1 <= count <= 10:
        raise ValueError("Use between 1 and 10 final slots for a new source")
    config = {
        "source": game["media_sha256"],
        "sport": game["sport"],
        "count": count,
        "revision": MODEL_REVISION,
        "device": engine.device,
        "version": 1,
    }
    directory = Path(root) / "scout" / digest(config)
    directory.mkdir(exist_ok=True, parents=True)
    target = directory / "proposals.json"
    if target.exists():
        cached = read(target)
        frames = cached["frames"]
        times = [int(t) for t in cached["request"]["questions"]]
        if (
            config != cached["config"]
            or cached["request"] != scout_request(game["sport"], times, frames)
            or cached["events"] != shortlist(times, cached["answers"], count)
            or any(file_digest(f["path"]) != f["sha256"] for f in frames)
        ):
            raise ValueError("Stale scout evidence or settings. Use a new output directory.")
        return {**game, "events": cached["events"], "scout": cached["scout"]}
    source, times = proposals(game, 2 * count)
    times.sort()
    frames = []
    for t in times:
        group = decoded_frames(game["video_path"], [(t - 2, t + 4)], 3, directory, "scout")
        if len(group) != 3:
            raise ValueError("Incomplete scout observation")
        frames += group
    req = scout_request(game["sport"], times, frames)
    answers, cost = engine.predict(req, frames)
    selected = shortlist(times, answers, count)
    scout = {
        "proposal": source,
        "selection": "Valen select probability",
        "cap": count,
        "examined": len(times),
        "cost": cost,
        "trace": str(target),
    }
    atomic(
        target,
        {
            "config": config,
            "request": req,
            "frames": frames,
            "answers": answers,
            "events": selected,
            "scout": scout,
        },
    )
    return {**game, "events": selected, "scout": scout}
