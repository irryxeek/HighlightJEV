"""Join the fixed P01 development comparisons. No inference or reference changes."""

import argparse
import json
from pathlib import Path

from .local_p01_reference import sha
from .offline_p01 import DATA, REVISION, SCOPE, TASK, write_json

BASE = DATA / "jev_frontiercut_local_eval_20261220"
MANUAL = DATA / "jev_frontiercut_official_pilot_v1"
AUTO = DATA / "jev_frontiercut_brief_v1"
REFERENCES = ("strict", "inclusive", "wider", "narrower")
BASELINES = {"manual": MANUAL / "P01", "auto": AUTO / "P01", "manual_review": MANUAL / "P01_distance"}
CONTROLS = [
    f"{version}_{mode}"
    for version in ("manual", "auto")
    for mode in ("single", "joint_last", "single_k", "generic_k")
] + ["manual_plain"]


def read(path):
    return json.loads(path.read_text())


def checked_events(result, reference):
    actual = result["events"]
    expected = reference["events"]
    if len(actual) != len(expected) or len(expected) != result["metrics"]["event_count"]:
        raise ValueError("Reference event count changed")
    for item, label in zip(actual, expected, strict=True):
        bounds = [round(label[k], 2) for k in ("start_s", "action_s", "end_s")]
        if item["id"] != label["id"] or item["source_window"] != bounds:
            raise ValueError("Wrong event ID or time")
    passed = [e["id"] for e in actual if not e["missing"] and e["coverage"] >= 0.8]
    if len(passed) != result["metrics"]["passed_events_ge_08"]:
        raise ValueError("Pass count differs from scoring receipt")
    return passed


def summarize(base):
    frozen = read(base / "reference/freeze.json")
    plans = {}
    folders = {**BASELINES, **{name: base / "arms" / name for name in CONTROLS}}
    for name, folder in folders.items():
        record = read(folder / "plan.json")
        plan = record["plan"]
        path = folder / "submission/result.mp4"
        export = read(path.with_suffix(".mp4.json"))
        if (
            export["cuts"] != plan["cuts"]
            or not export["decoded"]
            or export["source_sha256"] != frozen["input_sha256"]
            or export["output_sha256"] != sha(path)
        ):
            raise ValueError(f"Delivery does not match plan for {name}")
        kept = plan.get("kept")
        if name == "manual_review":
            kept = [row for row in record["decisions"] if row["verdict"] != "far"]
        plans[name] = dict(
            kept=len(kept),
            clips=len(plan["cuts"]),
            seconds=export["duration"],
            video_sha256=export["output_sha256"],
            scores={},
        )
    for version in ("manual", "auto"):
        for suffix in ("_single_k", "_generic_k"):
            if plans[version + suffix]["kept"] != plans[version]["kept"]:
                raise ValueError("Mismatched quota")
    hashes = {}
    for variant in REFERENCES:
        ref_file = base / f"reference/{variant}.json"
        expected = frozen["variants"][variant]["sha256"]
        ref = read(ref_file)
        if sha(ref_file) != expected or ref["input_sha256"] != frozen["input_sha256"]:
            raise ValueError("Local reference drift")
        hashes[variant] = expected
        for part in ("original", *CONTROLS):
            folder = base / "scores" / f"{part}_{variant}"
            report = read(folder / "summary.json")
            staged = sha(folder / f"references/{TASK}/events.json")
            if (
                report["task_id"] != TASK
                or report["official"] is not False
                or report["evaluator"]["revision"] != REVISION
                or report["reference"]["sha256"] != expected
                or report["reference"]["staged_sha256"] != staged
                or read(folder / f"references/{TASK}/events.json") != {**ref, **SCOPE}
            ):
                raise ValueError(f"Incorrect reference or scorer for {folder}")
            names = list(BASELINES) if part == "original" else [part]
            if sorted(row["system"] for row in report["results"]) != sorted(names):
                raise ValueError(f"Unexpected submissions for {folder}")
            for row in report["results"]:
                dest = plans[row["system"]]
                if (
                    row["status"] != "scored"
                    or row["official"] is not False
                    or row["reference_sha256"] != staged
                    or row["source_sha256"] != frozen["input_sha256"]
                    or row["candidate_sha256"] != dest["video_sha256"]
                    or abs(row["duration_s"] - dest["seconds"]) > 0.01
                ):
                    raise ValueError(f"Bad score receipt for {folder}")
                dest["scores"][variant] = dict(
                    score=row["score"],
                    passed=checked_events(row, ref),
                    metrics=row["metrics"],
                    trace=row["alignment"]["trace_fraction"],
                    inversions=row["chronology"]["inversions"],
                )
    return dict(**SCOPE, task=TASK, revision=REVISION, reference_sha256=hashes, results=plans)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--save", type=Path, help="Optional new JSON audit file")
    args = parser.parse_args()
    data = summarize(args.base)
    if args.save:
        write_json(args.save, data)
    print("Local-only   kept clips seconds   strict inclusive wider narrower   passed   focus")
    for name, row in data["results"].items():
        scores = row["scores"]
        primary = scores["strict"]
        print(
            f"{name:20} {row['kept']:2d} {row['clips']:2d} {row['seconds']:5.1f}",
            " ".join(f"{scores[key]['score']:5.2f}" for key in REFERENCES),
            f"{len(primary['passed']):2d} {primary['metrics']['focus_fraction']:6.2%}",
        )


if __name__ == "__main__":
    main()
