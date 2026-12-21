"""Offline side-by-side playback of the matched edits. This private viewer contains source frames."""

import json
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_evidence, story_watch
from . import story_matched as job
from . import story_matched_clock as clock

NAMES = dict(
    shape="只按结构",
    salience="通用高光",
    direct="直接问要不要留",
    manual="手写拆题",
    auto="自动拆题",
    flat="手写题取平均",
    wrong="手写题错用一位",
    manual_twice="手写 · 正反序平均",
    auto_twice="自动 · 正反序平均",
)


def material(code):
    job.check_time()
    grid = job.frozen(code)
    path = job.ROOT / code
    result = read(path / "comparison.json")
    media = read(path / "delivery/movies.json")
    receipt = read(path / "delivery/summary.json")
    more = read(path / "clock/review.json")
    variation = [read(path / "clock" / f"{job.BUDGET[code] + d}.json") for d in clock.OFFSETS]
    if (
        receipt["report"] != digest(result)
        or receipt["delivery"] != digest(media)
        or more["old"] != digest(result)
        or more["grids"] != digest(variation)
        or result["official"]
    ):
        raise ValueError("Mismatched delivery")
    ref = story_evidence.examples(code)
    if result["proof"]["references"] != digest(ref):
        raise ValueError("Changed reference")
    src, duration, words, _ = job.pilot.inputs(code)
    if file_digest(src) != grid["inputs"]["source"]:
        raise ValueError("Changed source")
    original = read(job.choice.ORIGINS["manual"] / code / "scores.json")["rows"]
    frames = read(job.pilot.ROOT / code / "frames.json")
    if digest(frames["sets"]) != frames["digest"]:
        raise ValueError("Changed frames")
    photos = {}
    methods = {}
    for key in job.ARMS:
        name = "take_" + key
        p = grid["plans"][name]
        rec = media[name]
        if name == rec["owner"] and file_digest(rec["path"]) != rec["sha256"]:
            raise ValueError("Changed movie")
        lines = [t for t in story_evidence.movie_timeline(code, p, words) if "source" in t]
        parts = []
        for n, (ids, line) in enumerate(zip(grid["diagnostics"][key]["indices"], lines, strict=True)):
            start, end = line["source"]
            midpoint = (end + start) / 2
            rows = range(ids[0], ids[1] + 1)
            frame = min(
                (f for i in rows for f in frames["sets"][i] if start <= f["pts"] <= end),
                key=lambda x: abs(x["pts"] - midpoint),
            )
            sha = frame["sha256"]
            if sha not in photos:
                if file_digest(frame["path"]) != sha:
                    raise ValueError("Changed local frame")
                photos[sha] = story_watch.thumbnail(frame)
            text = " ".join(original[i]["asr"]["inside"].strip() for i in rows).strip()
            chapter = "ABC"[n // 2] if code == "P05" else ""
            marks = story_evidence.trace([[start, end]], ref)
            parts.append(
                dict(
                    source=[start, end],
                    video=line["output"],
                    read=text,
                    photo=sha,
                    time=frame["pts"],
                    section=chapter,
                    hit=marks["complete"],
                    partial=marks["partial"],
                )
            )
        info = result["results"][name]
        record = dict(
            name=NAMES[key],
            movie=Path(rec["path"]).resolve().as_uri(),
            duration=rec["duration"],
            owner=NAMES[rec["owner"][5:]],
            cuts=parts,
            linked=len(info["linked"]),
        )
        clockdata = more["results"][name]
        if code == "P05":
            record.update(
                totals=info["anywhere"]["counts"],
                correct=info["chapter"]["counts"],
                series=[s["chapter"]["counts"][1] for s in clockdata],
            )
        else:
            record.update(
                complete=info["count"], ending=info["ending"], series=[s["count"] for s in clockdata]
            )
        methods[key] = record
    return dict(duration=duration, source=src.resolve().as_uri(), items=methods, images=photos, ref=ref)


def build():
    source = Path(__file__).with_name("story_matched_view.html")
    page = source.read_text()
    data = {c: material(c) for c in job.CODES}
    if page.count("/*DATA*/") != 1:
        raise ValueError("Wrong template")
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    target = story_watch.DEST / "story_matched.html"
    target.parent.mkdir(exist_ok=True, parents=True)
    result = page.replace("/*DATA*/", text)
    if target.exists() and target.read_text() != result:
        backup = target.with_name(f"story_matched.{file_digest(target)[:12]}.html")
        if not backup.exists():
            backup.write_bytes(target.read_bytes())
    target.write_text(result)
    print(target, target.stat().st_size, [(k, len(v["images"])) for k, v in data.items()])


if __name__ == "__main__":
    build()
