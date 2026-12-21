"""Retrospective local diagnostics. Reference intervals are inaccessible to the editor."""

import argparse
import json
import re
import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import correlate
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local_p05 as interview
from . import local_p05_media as audio
from . import pilot
from .local_p01_arms import BASE, check_time
from .story_choice import DEST, PROTOCOL


def anchors():
    pairs = re.findall(r"^\| ([^|]+?) \| (\d+\.\d+)–(\d+\.\d+) \|$", PROTOCOL.read_text(), re.MULTILINE)
    if len(pairs) != 9:
        raise ValueError("Wrong diagnostic interval list")
    return {name: [float(a), float(b)] for name, a, b in pairs}


def examples(code):
    if code == "P08":
        return anchors()
    src = pilot.DATA / "tasks/en/P05-0001/instruction.md"
    transcript = pilot.ROOT / "words/P05.json"
    path = BASE / "p05/reference.json"
    interview.read_reference(path, src, transcript)
    return {
        f"{point['id']}-{i}-{j}": ev["seconds"]
        for point in read(path)["points"]
        for i, part in enumerate(point["parts"])
        for j, ev in enumerate(part["evidence"])
    }


def trace(cuts, windows):
    chosen = interview.union(cuts)
    result = interview.overlap(windows.values(), chosen)
    for key in ("intersections", "union_seconds", "iou"):
        del result[key]
    complete = [
        name for name, (a, b) in windows.items() if any(start <= a and b <= end for start, end in chosen)
    ]
    partial = [
        name
        for name, (a, b) in windows.items()
        if name not in complete and any(start < b and end > a for start, end in chosen)
    ]
    return dict(**result, complete=complete, partial=partial, diagnostic_count=len(windows))


def movie_timeline(code, plan, words):
    if code == "P05":
        return interview.timeline(plan, words)
    out = []
    clock = 0
    for a, b in plan["cuts"]:
        if not 0 <= a < b or out and a < out[-1]["source"][1]:
            raise ValueError("Invalid order")
        out.append(dict(source=[a, b], output=[clock, clock + (b - a)]))
        clock += b - a
    if not 180 <= clock <= 300 or abs(clock - plan["duration"]) > 0.0001:
        raise ValueError("Movie length changed")
    return out


def audio_patch(original, actual, center, when):
    # Independent 1 s checks. Permit up to 80 ms mismatch, measure rather than repair it.
    x = audio.section(original, center - 0.58, center + 0.58)
    y = audio.section(actual, when - 0.50, when + 0.50)
    if len(x) < len(y) or not len(y):
        raise ValueError("Out of range audio")
    y = y - y.mean()
    cum = np.r_[0.0, np.cumsum(x)]
    squared = np.r_[0.0, np.cumsum(x * x)]
    n = len(y)
    energy = np.maximum(0.0, squared[n:] - squared[:-n] - (cum[n:] - cum[:-n]) ** 2 / n)
    if np.linalg.norm(y) < 1e-5 or energy.max() < 1e-10:
        return dict(ncc=None, lag_ms=None)
    ncc = correlate(x, y, mode="valid", method="fft") / (
        np.maximum(1e-10, np.sqrt(energy)) * np.linalg.norm(y)
    )
    idx = int(np.argmax(ncc))
    return dict(ncc=round(float(ncc[idx]), 5), lag_ms=round(1000 * ((idx / audio.RATE) - 0.08), 4))


def check_delivery(folder, plan, m, code, source_audio, source_hash, words):
    movie = Path(m["path"])
    side = read(movie.with_suffix(".mp4.json"))
    if (
        file_digest(movie) != m["sha256"]
        or m["sha256"] != side["output_sha256"]
        or side["source_sha256"] != source_hash
        or not side["decoded"]
        or not side["has_audio"]
        or m["duration"] != side["duration"]
    ):
        raise ValueError("Unverified rendered media")
    if code == "P05":
        if plan["cuts"] != side["plan"]["cuts"] or [(c["title"], c["cuts"]) for c in plan["chapters"]] != [
            (c["title"], c["cuts"]) for c in side["plan"]["chapters"]
        ]:
            raise ValueError("Rendered card placement differs from plan")
    elif plan["cuts"] != side["cuts"]:
        raise ValueError("Rendered cut mismatch")
    timeline = movie_timeline(code, plan, words)
    if abs(timeline[-1]["output"][1] - side["duration"]) > 0.08:
        raise ValueError("Clock mismatch")
    probe = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,display_aspect_ratio",
                "-of",
                "json",
                str(movie),
            ]
        )
    )["streams"][0]
    # Only the interview brief explicitly requires 16:9. The film is 640x360
    # without a declared sample or display aspect ratio in the source exports.
    if code == "P05" and probe.get("display_aspect_ratio") != "16:9":
        raise ValueError("Interview aspect mismatch")
    if min(probe["width"], probe["height"]) <= 0:
        raise ValueError("Invalid frame dimensions")
    actual = audio.pcm(movie)
    patches = []
    cards = []
    edges = []
    for row in timeline:
        lo, hi = row["output"]
        if "source" not in row:
            cards.append(float(np.max(abs(audio.section(actual, lo + 0.05, hi - 0.05)))))
            continue
        a, b = row["source"]
        for x in (0.1, 0.5, 0.9):
            delta = max(0.60, min(x * (b - a), b - a - 0.60))
            patches.append(
                dict(
                    src=a + delta, out=lo + delta, **audio_patch(source_audio, actual, a + delta, lo + delta)
                )
            )
        for t in (a, b):
            edges.extend([t, i] for i, (start, end, _) in enumerate(words) if start + 1e-6 < t < end - 1e-6)
    valid = [p for p in patches if p["ncc"] is not None]
    return dict(
        sha256=m["sha256"],
        duration=m["duration"],
        clips=len(plan["cuts"]),
        video=probe,
        card_max=max(cards, default=None),
        word_intersections=edges,
        patches=patches,
        min_ncc=min((p["ncc"] for p in valid), default=None),
        max_lag_ms=max((abs(p["lag_ms"]) for p in valid), default=None),
    )


def audit(folder, code):
    check_time()
    source, _, words, meta = pilot.inputs(code)
    evidence = examples(code)
    if file_digest(PROTOCOL) != read(DEST / code / "inputs.json")["protocol"]:
        raise ValueError("Protocol drift")
    plans = read(folder / "plans.json")["plans"]
    movies = read(folder / "movies.json")
    if set(movies) != set(plans):
        raise ValueError("Not all plans rendered")
    raw = audio.pcm(source)
    output = {}
    for label, plan in plans.items():
        check_time()
        summary = trace(plan["cuts"], evidence)
        ref = check_delivery(folder, plan, movies[label], code, raw, meta["source"], words)
        output[label] = dict(physical=ref, evidence=summary)
        print(
            code,
            label,
            ref["duration"],
            ref["clips"],
            len(ref["word_intersections"]),
            ref["min_ncc"],
            ref["max_lag_ms"],
            len(summary["complete"]),
            summary["intersection_seconds"],
            summary["selected_coverage"],
            summary["complete"],
            flush=True,
        )
    save(
        folder / "evidence.json",
        dict(
            official=False,
            scope="development only; intervals do not measure semantic content",
            evidence=digest(evidence),
            plan=digest(plans),
            results=output,
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEST)
    parser.add_argument("--tasks", nargs="+", default=["P05", "P08"], choices=["P05", "P08"])
    args = parser.parse_args()
    for code in args.tasks:
        audit(args.root / code, code)
