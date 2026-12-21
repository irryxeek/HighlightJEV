"""Offline inspectable montage of the measured decisions, with no media in the repository."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_equal_view as view
from . import p01_restart_trace as trace

trial = trace.trial
DEST = trial.ROOT.parent / "viewer" / "p01_restart.html"


def build_data():
    trial.check_resource()
    log = trace.main()
    doc = read(trial.ROOT / "comparison.json")
    baseline = read(trial.eq.ROOT / "comparison.json")
    inputs = read(trial.ROOT / "inputs.json")
    answers = read(trial.ROOT / "answers.json")["runs"]
    frames = read(trial.eq.rev.ROOTS["manual"] / "frames.json")
    if frames["digest"] != digest(frames["sets"]):
        raise ValueError("Stale pictures")
    source = trial.pilot.inputs("P01")[0].resolve()
    if file_digest(source) != inputs["source"]:
        raise ValueError("Source drift")
    output = {}
    pictures = {}
    seen = set()
    indices = set(v["index"] for v in log["targets"].values())
    for group, methods in log["curves"].items():
        for method, item in methods.items():
            indices.update(item["priority"])
            for count in (8, 17):
                tag = f"{group}_{method}_{count}"
                record = (baseline if method == "three" else doc)["systems"][tag]
                folder = trial.eq.ROOT.name if method == "three" else trial.ROOT.name
                root, main, saved = view.watch.resolve(folder, tag)
                media = read(root / "summary.json")["results"][main]
                if record["plan"] != saved or media["video_sha256"] != record["video_sha256"]:
                    raise ValueError("Wrong reel reference")
                path = Path(read(root / "movies.json")[media["receipt"]]["path"]).resolve()
                if path not in seen:
                    if file_digest(path) != record["video_sha256"]:
                        raise ValueError("Wrong reel")
                    seen.add(path)
                ordered = {str(v): i for i, v in enumerate(item["priority"][:count], 1)}
                scores = record["scores"]["strict"]
                output[tag] = dict(
                    priority=ordered,
                    passed=scores["passed"],
                    score=scores["score"],
                    positions=record["positions"],
                    uri=path.as_uri(),
                    kept=saved["kept"],
                    cuts=saved["cuts"],
                    credits={q: r["credit"] for q, r in record["events"].items()},
                    precision=scores["metrics"]["focus_fraction"],
                )
    original = {key: read(root / "scores.json")["rows"] for key, root in trial.eq.rev.ROOTS.items()}
    segments = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for index in sorted(indices):
            key = str(index)
            donor = inputs["donors"].get(key)
            shots = {"core": frames["sets"][index]}
            if donor is not None:
                shots.update(trail=frames["sets"][index + 1][:5], away=frames["sets"][donor + 1][:5])
            ids = {}
            for kind, fs in shots.items():
                ids[kind] = [f["sha256"] for f in fs]
                needed = [f for f in fs if f["sha256"] not in pictures]
                for f, pic in zip(needed, pool.map(view.thumbnail, needed), strict=True):
                    pictures[f["sha256"]] = pic
            row = original["manual"][index]
            active = [g for g, x in inputs["groups"].items() if index in x]
            segments[key] = dict(
                start=row["start"],
                end=row["end"],
                active=active,
                ids=ids,
                donor=donor,
                words=row["asr"]["inside"],
                old={k: v[index]["scores"] for k, v in original.items()},
                later={k: x["table"][key]["p"] for k, x in answers.items()} if donor is not None else {},
            )
    return dict(
        source=source.as_uri(),
        curves=log["curves"],
        targets=log["targets"],
        output=output,
        pictures=pictures,
        segments=segments,
    )


def emit(template, dest, data):
    doc = template.read_text()
    if doc.count("/*DATA*/") != 1:
        raise ValueError("Wrong template")
    html = doc.replace(
        "/*DATA*/", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    )
    if dest.is_file() and dest.read_text() != html:
        backup = dest.with_name(dest.stem + "." + file_digest(dest)[:12] + ".html")
        if not backup.exists():
            backup.write_bytes(dest.read_bytes())
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(html)
    print(dest, dest.stat().st_size)


if __name__ == "__main__":
    data = build_data()
    print("inputs", len(data["segments"]), len(data["pictures"]))
    emit(Path(__file__).with_name("p01_restart_view.html"), DEST, data)
