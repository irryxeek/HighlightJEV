"""Score only new rendered P01 edits, check every receipt and join the archived controls."""

import argparse
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.contracts import digest

from .local_p01_arms import check_time
from .local_p01_reference import sha
from .local_p01_summary import BASE, REFERENCES, checked_events, read, summarize
from .offline_p01 import REVISION, SCOPE, TASK

ROOT = BASE.parent / "jev_frontiercut_recheck_20261220/p01"


def verify_one(folder, variant, name, movie, reference, expected):
    report = read(folder / "summary.json")
    staged_file = folder / f"references/{TASK}/events.json"
    staged = sha(staged_file)
    if (
        report["task_id"] != TASK
        or report["official"] is not False
        or report["evaluator"]["revision"] != REVISION
        or report["reference"]["sha256"] != expected
        or report["reference"]["staged_sha256"] != staged
        or read(staged_file) != {**reference, **SCOPE}
        or len(report["results"]) != 1
    ):
        raise ValueError(f"Wrong {name} receipt for {variant}")
    row = report["results"][0]
    if (
        row["system"] != name
        or row["status"] != "scored"
        or row["official"] is not False
        or row["reference_sha256"] != staged
        or row["source_sha256"] != reference["input_sha256"]
        or row["candidate_sha256"] != movie["sha256"]
        or abs(row["duration_s"] - movie["duration"]) > 0.01
    ):
        raise ValueError(f"Wrong cut or score for {name} {variant}")
    return dict(
        score=row["score"],
        passed=checked_events(row, reference),
        metrics=row["metrics"],
        trace=row["alignment"]["trace_fraction"],
        inversions=row["chronology"]["inversions"],
    )


def evaluate(root, score):
    controls = summarize(BASE)
    if controls != read(BASE / "p01_summary.json"):
        raise ValueError("Archived results changed")
    reference_files = {v: BASE / f"reference/{v}.json" for v in REFERENCES}
    if {v: sha(p) for v, p in reference_files.items()} != controls["reference_sha256"]:
        raise ValueError("Reference change")
    records = read(root / "movies.json")
    plans = read(root / "plans.json")["plans"]
    if sorted(key for m in records.values() for key in m["uses"]) != sorted(plans):
        raise ValueError("Missing or duplicate plan")
    new = []
    table = {}
    for name, m in records.items():
        movie = Path(m["path"])
        sidecar = read(movie.with_suffix(".mp4.json"))
        if (
            sha(movie) != m["sha256"]
            or sidecar["output_sha256"] != m["sha256"]
            or not sidecar["decoded"]
            or sidecar["duration"] != m["duration"]
            or sidecar["source_sha256"] != read(BASE / "reference/freeze.json")["input_sha256"]
            or digest(sidecar["cuts"]) != m["cuts"]
            or any(plans[x]["cuts"] != sidecar["cuts"] for x in m["uses"])
        ):
            raise ValueError("Video does not match named plans")
        if m["archived"]:
            original = controls["results"][name]
            if original["video_sha256"] != m["sha256"]:
                raise ValueError("Different baseline")
            table[name] = original["scores"]
        else:
            table[name] = {}
            new.extend((name, v) for v in REFERENCES)

    def single(pair):
        check_time()
        name, v = pair
        m = records[name]
        folder = root / "scores" / f"{name}_{v}"
        if score and not (folder / "summary.json").exists():
            # Keep interrupted jobs as evidence and start a fresh directory.
            if folder.exists():
                saved = folder.with_name(folder.name + "_partial")
                if saved.exists():
                    raise FileExistsError(saved)
                folder.rename(saved)
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "jev_frontiercut.offline_p01",
                    "--reference",
                    str(reference_files[v]),
                    "--output",
                    str(folder),
                    "--cache-dir",
                    str(BASE / "harness/shared"),
                    "--candidate",
                    name + "=" + m["path"],
                ],
                check=True,
            )
        return (
            name,
            v,
            verify_one(folder, v, name, m, read(reference_files[v]), controls["reference_sha256"][v]),
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        for name, v, value in pool.map(single, new):
            table[name][v] = value
    result = {}
    for name, m in records.items():
        for arm in m["uses"]:
            result[arm] = dict(
                kept=len(plans[arm]["kept"]),
                clips=len(plans[arm]["cuts"]),
                seconds=m["duration"],
                video_sha256=m["sha256"],
                receipt=name,
                scores=table[name],
            )
    output = dict(
        **SCOPE, task=TASK, revision=REVISION, reference_sha256=controls["reference_sha256"], results=result
    )
    save(root / "summary.json", output)
    for arm in plans:
        r = result[arm]
        s = r["scores"]["strict"]
        useful = s["metrics"]["useful_seconds"]
        print(
            arm,
            r["kept"],
            r["clips"],
            round(r["seconds"], 2),
            *[r["scores"][v]["score"] for v in REFERENCES],
            len(s["passed"]),
            useful,
            round(r["seconds"] - useful, 2),
            s["metrics"]["focus_fraction"],
            s["passed"],
            flush=True,
        )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--score", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    check_time()
    evaluate(args.root, args.score)
