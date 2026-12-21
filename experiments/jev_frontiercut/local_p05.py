"""Reproduce the local P05 comparison from frozen ASR evidence and an explicit semantic review."""

import os
import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

from . import local_p05_media as media

REFERENCE_SHA256 = "0d6e314848bd128dc7b17abfc2b178da41718490d3564c5fa2bf3dff1c34432e"
REVIEW_SHA256 = "38c99c6e871e18afd722f85f4da41aaa944572b66f0305240fb11d17723beb55"
DATA = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")))
VERSIONS = {"pilot": "jev_frontiercut_official_pilot_v1", "brief": "jev_frontiercut_brief_v1"}
TOPICS = {"A": "chemistry", "B": "hall", "C": "davis"}
POINTS = [f"{topic}{n}" for topic in TOPICS for n in range(1, 5)]
STATUSES = ("retained", "partial", "missing", "unverified")


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check(path, expected):
    if sha256(path) != expected:
        raise ValueError(f"Reviewed input changed: {path}")


def union(spans):
    intervals = []
    for a, b in sorted(spans):
        if not 0 <= a < b or not math.isfinite(b):
            raise ValueError("Invalid time span")
        if intervals and a <= intervals[-1][1]:
            intervals[-1][1] = max(b, intervals[-1][1])
        else:
            intervals.append([a, b])
    return intervals


def seconds(spans):
    return round(math.fsum(b - a for a, b in spans), 5)


def overlap(reference, selected):
    r, s = union(reference), union(selected)
    common = [[max(a, c), min(b, d)] for a, b in r for c, d in s if a < d and c < b]
    ref, sel, both, total = map(seconds, (r, s, common, union(r + s)))
    return dict(
        reference_seconds=ref,
        selected_seconds=sel,
        intersection_seconds=both,
        union_seconds=total,
        reference_coverage=round(both / ref, 8) if ref else None,
        selected_coverage=round(both / sel, 8) if sel else None,
        iou=round(both / total, 8) if total else None,
        intersections=common,
    )


def evidence(words, pair):
    i, j = pair
    if not 0 <= i <= j < len(words):
        raise ValueError("Invalid transcript span")
    return dict(
        tokens=[i, j],
        seconds=[words[i][0], words[j][1]],
        quote="".join(w for _, _, w in words[i : j + 1]).strip(),
    )


def read_reference(path, instruction, transcript):
    check(path, REFERENCE_SHA256)
    ref = json.loads(path.read_text())
    for source, saved in zip((instruction, transcript), ref["inputs"], strict=True):
        check(source, saved["sha256"])
    words = json.loads(transcript.read_text())["words"]
    windows = {}
    for point in ref["points"]:
        items = [e for part in point["parts"] for e in part["evidence"]]
        if not all(evidence(words, e["tokens"]) == e for e in items):
            raise ValueError("Transcript and reference disagree")
        windows[point["id"]] = union(e["seconds"] for e in items)
    if list(windows) != POINTS:
        raise ValueError("Incomplete reference")
    return words, windows


def timeline(plan, words):
    rows = []
    offset = 0
    if plan["cuts"] != [cut for chapter in plan["chapters"] for cut in chapter["cuts"]]:
        raise ValueError("Inconsistent plan cuts")
    for topic, chapter in zip(TOPICS, plan["chapters"], strict=True):
        if chapter["id"] != TOPICS[topic] or not chapter["cuts"]:
            raise ValueError("Unexpected chapter structure")
        end = round(offset + plan["card_seconds"], 5)
        rows.append(dict(topic=topic, title=chapter["title"], output=[offset, end]))
        offset = end
        for a, b in chapter["cuts"]:
            ids = [i for i, (s, e, _) in enumerate(words) if s < b and a < e]
            if not ids:
                raise ValueError("Excerpt has no ASR evidence")
            end = round(offset + b - a, 5)
            rows.append(
                dict(
                    topic=topic,
                    source=[a, b],
                    output=[offset, end],
                    transcript=evidence(words, [ids[0], ids[-1]]),
                    edge_tokens=[i for i in ids if words[i][0] < a or words[i][1] > b],
                )
            )
            offset = end
    if not math.isclose(offset, plan["seconds"], abs_tol=1e-5):
        raise ValueError("Playback duration mismatch")
    return rows


def locate(words, pair, rows):
    """Return every playback instance of a cited transcript span, including cross-chapter evidence."""
    item = evidence(words, pair)
    left, right = item["seconds"]
    views = []
    for row in rows:
        if "source" not in row:
            continue
        a, b = row["source"]
        if a <= left < right <= b:
            delta = row["output"][0] - a
            views.append(dict(topic=row["topic"], output=[round(t + delta, 5) for t in (left, right)]))
    if not views:
        raise ValueError(f"Cited words absent or cut apart: {pair}")
    return dict(**item, playback=views)


def summarize(windows, words, rows, review):
    """Time overlap and reviewer labels are independent. The latter are never inferred from overlap."""
    cuts = [r["source"] for r in rows if "source" in r]
    if set(review) != set(POINTS):
        raise ValueError("Missing or unexpected point IDs")
    points, topics = {}, {}
    for key in POINTS:
        item = review[key]
        status = item["status"]
        if status not in STATUSES or not item["reason"].strip():
            raise ValueError("Invalid review")
        if status in ("partial", "retained") and not item["support"]:
            raise ValueError("Positive assessment without cited speech")
        if status == "missing" and item["support"]:
            raise ValueError("Use context for non-supporting mentions")
        points[key] = dict(
            status=status,
            reason=item["reason"],
            time=overlap(windows[key], cuts),
            support=[locate(words, pair, rows) for pair in item["support"]],
            context=[locate(words, pair, rows) for pair in item["context"]],
        )
    for topic in TOPICS:
        ref = [span for k in POINTS if k[0] == topic for span in windows[k]]
        same = [r["source"] for r in rows if "source" in r and r["topic"] == topic]
        topics[topic] = dict(all_speech=overlap(ref, cuts), same_chapter=overlap(ref, same))
    counts = Counter(p["status"] for p in points.values())
    return dict(
        counts={k: counts[k] for k in STATUSES},
        time=overlap([span for k in POINTS for span in windows[k]], cuts),
        topics=topics,
        points=points,
    )


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


def inspect_repair(root, out, model, source_audio, words, windows, pilot_cuts):
    """Post-review control only. Keep this result outside the two-version comparison."""
    directory = root / VERSIONS["pilot"] / "P05_boundary"
    check(directory / "delivery.json", "7547af0c51670275444abfe16fd60367f8711e0ed932eef5e9a28d36e59bbf61")
    check(directory / "changes.json", "d10b160a121dd76cbf9e00ad8db25f72b987ba7f7f9c63029e6a54a5384625b7")
    trace = json.loads((directory / "delivery.json").read_text())["trace"]
    changes = json.loads((directory / "changes.json").read_text())["changes"]
    movie = directory / "submission/result.mp4"
    check(movie, trace["output_sha256"])
    plan = trace["plan"]
    added = [c["range"] for c in changes]
    if union(plan["cuts"]) != union(pilot_cuts + added):
        raise ValueError("Repair differs from disclosed changes")
    rows = timeline(plan, words)
    info = media.inspect_media(movie, source_audio, rows)
    asr = media.recheck_boundaries({"repair": movie}, model, repair=True)
    save(
        out / "repair_check.json",
        dict(
            scope="post-review development control",
            movie_sha256=trace["output_sha256"],
            changes=changes,
            added_time=overlap([s for k in POINTS for s in windows[k]], added),
            media=info,
            timeline=rows,
            boundary_asr=asr,
        ),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--frames", action="store_true")
    parser.add_argument("--asr-model", type=Path, help="Optional local faster-whisper directory")
    parser.add_argument("--repair-model", type=Path, help="Check only the existing post-review repair")
    args = parser.parse_args()
    root = args.data
    out = root / "jev_frontiercut_local_eval_20261220/p05"
    source = root / "FrontierCutBench/tasks/en/P05-0001"
    words, windows = read_reference(
        out / "reference.json", source / "instruction.md", root / VERSIONS["pilot"] / "words/P05.json"
    )
    review_path = out / "review.json"
    check(review_path, REVIEW_SHA256)
    review = json.loads(review_path.read_text())
    files = {"source": source / "environment/Input/interview.mp4"}
    check(files["source"], review["source_sha256"])
    check(out / "boundary_asr.json", review["boundary_asr_sha256"])
    if review["reference_sha256"] != REFERENCE_SHA256:
        raise ValueError("Review belongs to another reference")
    original = media.pcm(files["source"])
    if args.repair_model:
        pilot = root / VERSIONS["pilot"] / "P05/plan.json"
        check(pilot, review["versions"]["pilot"]["plan_sha256"])
        cuts = json.loads(pilot.read_text())["plan"]["cuts"]
        inspect_repair(root, out, args.repair_model, original, words, windows, cuts)
        return
    results, cuts = {}, {}
    for name, folder in VERSIONS.items():
        version = review["versions"][name]
        directory = root / folder / "P05"
        plan_path = directory / "plan.json"
        files[name] = directory / "submission/result.mp4"
        check(plan_path, version["plan_sha256"])
        check(files[name], version["movie_sha256"])
        plan = json.loads(plan_path.read_text())["plan"]
        rows = timeline(plan, words)
        info = media.inspect_media(files[name], original, rows)
        if args.frames:
            matches = media.sample_frames(files[name], files["source"], rows, out / f"{name}.jpg")
            save(out / f"{name}_frames.json", matches)
        cuts[name] = plan["cuts"]
        results[name] = dict(
            **summarize(windows, words, rows, version["judgments"]),
            media=info,
            timeline=rows,
            observations=version["observations"],
        )
        print(name, results[name]["counts"], results[name]["time"]["intersection_seconds"])
    if args.asr_model:
        save(out / "boundary_asr_recomputed.json", media.recheck_boundaries(files, args.asr_model))
    save(
        out / "evaluation.json",
        dict(
            scope="P05-0001 local development review",
            reference_sha256=REFERENCE_SHA256,
            review_sha256=REVIEW_SHA256,
            versions=results,
            pilot_vs_brief=overlap(cuts["pilot"], cuts["brief"]),
        ),
    )


if __name__ == "__main__":
    main()
