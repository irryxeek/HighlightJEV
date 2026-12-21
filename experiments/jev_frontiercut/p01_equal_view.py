"""Local-only basketball editing audit, using the exact archived frame inputs."""

import argparse
import base64
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_equal as eq
from . import p01_equal_eval as audit
from . import p01_watch as watch

DEST = watch.WORK / "viewer" / "p01_equal.html"


def thumbnail(f):
    eq.arms.check_time()
    sha = f["sha256"]
    if file_digest(f["path"]) != sha:
        raise ValueError("Frame mismatch")
    name = eq.ROOT / "input_preview" / (sha + ".jpg")
    if not name.exists():
        data = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-threads",
                "1",
                "-i",
                f["path"],
                "-frames:v",
                "1",
                "-vf",
                "scale=384:-2",
                "-threads",
                "1",
                "-c:v",
                "mjpeg",
                "-q:v",
                "4",
                "-f",
                "image2pipe",
                "pipe:1",
            ],
            check=True,
            capture_output=True,
            timeout=45,
        ).stdout
        if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
            raise ValueError("Missing JPEG")
        name.parent.mkdir(exist_ok=True, parents=True)
        name.write_bytes(data)
    data = name.read_bytes()
    return dict(t=round(f["pts"], 4), img="data:image/jpeg;base64," + base64.b64encode(data).decode())


def collect():
    data, records = audit.banks()
    candidates = {i for row in records.values() for i in row["plan"]["kept"]}
    candidates.update(r["core"] for r in records["generic_8"]["positions"].values())
    extras = set().union(*data["source"]["eligible"].values())
    candidates.update(extras)
    original = read(eq.rev.ROOTS["manual"] / "frames.json")
    if original["digest"] != digest(original["sets"]):
        raise ValueError("Frame index changed")
    observations = {k: read(p / "scores.json")["rows"] for k, p in eq.rev.ROOTS.items()}
    singles = {k: read(eq.arms.BASE / "arms" / (k + "_single") / "scores.json")["rows"] for k in eq.rev.ROOTS}
    windows = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i in sorted(candidates):
            row = observations["manual"][i]
            extra = read(eq.rev.DEST / "responses" / f"dense_{i}.json") if i in extras else None
            frames = list(pool.map(thumbnail, original["sets"][i]))
            supplemented = list(pool.map(thumbnail, extra["frames"])) if extra else []
            if len(frames) != 10 or len(supplemented) != (20 if extra else 0):
                raise ValueError("Incomplete observation")
            checks = {}
            for kind, rr in observations.items():
                follow = extra["probabilities"] if i in data["source"]["eligible"][kind] else None
                single = singles[kind][i]["scores"]["edit"]
                joint = rr[i]["scores"]
                for method, score in eq.values(single, joint, follow).items():
                    if data["scores"][kind + "_" + method][i] != score:
                        raise ValueError("Different edit evidence")
                checks[kind] = dict(single=single, **joint, follow=follow)
            windows[i] = dict(
                start=row["start"],
                end=row["end"],
                inside=row["asr"]["inside"],
                frames=frames,
                dense=supplemented,
                checks=checks,
            )
    print(
        "windows",
        len(windows),
        "images",
        sum(len(x["frames"]) + len(x["dense"]) for x in windows.values()),
        flush=True,
    )
    return data, windows


def build():
    data, windows = collect()
    doc = read(eq.ROOT / "comparison.json")
    if doc["official"] or not doc["development"] or doc["source"] != digest(data):
        raise ValueError("Wrong selection version")
    for name, entry in doc["systems"].items():
        cuts, strict, _, _, sha, uri = watch.records(eq.ROOT.name, name)
        if (cuts, strict, sha, uri) != (
            entry["plan"]["cuts"],
            entry["scores"]["strict"],
            entry["video_sha256"],
            entry["uri"],
        ):
            raise ValueError("Changed movie")
    cfg = dict(
        rows=doc["systems"],
        clips=windows,
        scores=data["scores"],
        refs=read(audit.BASE / "reference/strict.json")["events"],
        details=data["details"],
    )
    raw = json.dumps(cfg, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    src = Path(__file__).with_suffix(".html").read_text()
    if src.count("@@EQUAL@@") != 1:
        raise ValueError("Invalid template")
    DEST.write_text(src.replace("@@EQUAL@@", raw))
    print(DEST, DEST.stat().st_size)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=["prepare", "build"])
    args = cli.parse_args()
    if args.mode == "prepare":
        collect()
    else:
        build()
