"""Paired chapter attribution for sealed P05 timelines and checks against exported dialogue."""

import argparse
import math
from pathlib import Path
from statistics import fmean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import interview_grid_eval as ev
from . import story_tolerance as job

ROOT = job.ROOT / "P05"
CODE = "P05"
FOLDER = ROOT / "delivery"


def coupling(a, b):
    same = ev.assess.overlap(a, b)["matching_slot_seconds"]
    shorter = min(a["seconds"], b["seconds"]) - job.job.CARDS
    if not 0 <= same <= shorter + 1e-6:
        raise ValueError("Impossible overlap")
    return dict(seconds=same, fraction=same / shorter)


def one_change(versions):
    rows = []
    for i in range(3):
        for mask in job.MASKS:
            if mask[i] != "0":
                continue
            alt = mask[:i] + "1" + mask[i + 1 :]
            a, b = (versions[k]["plan"] for k in (mask, alt))
            diff = [
                j
                for j, (x, y) in enumerate(zip(a["chapters"], b["chapters"], strict=True))
                if x["cuts"] != y["cuts"]
            ]
            rows.append(
                dict(
                    chapter=i,
                    start=mask,
                    end=alt,
                    own=i in diff,
                    others=[j for j in diff if j != i],
                    shared=coupling(a, b),
                )
            )
    return rows


def contrast(reports):
    x, y = (reports[m] for m in job.MODES)

    def safe(k):
        return all(
            y["series"][k][field] >= x["series"][k][field]
            for field in ("main_items", "main_pairs", "total_items", "total_pairs")
        )

    return y["main"] > x["main"] and y["mean"] >= x["mean"] and all(safe(k) for k in job.EXPORTED)


def check_family(family, plans, timelines):
    out = {}
    for mode in job.MODES:
        versions = {t: {m: r[family + "_" + m + "_" + mode] for m in job.MASKS} for t, r in plans.items()}
        overlap = {t: coupling(*(r[m]["plan"] for m in job.EXPORTED)) for t, r in versions.items()}
        series = {}
        for mask in job.EXPORTED:
            key = family + "_" + mask + "_" + mode
            points = {t: r[key]["chapter"]["counts"][1:] for t, r in timelines.items()}
            series[mask] = dict(
                values=points,
                main_items=points["330"][0],
                main_pairs=points["330"][1],
                total_items=sum(p[0] for p in points.values()),
                total_pairs=sum(p[1] for p in points.values()),
            )
        trial = {t: one_change(r) for t, r in versions.items()}
        others = {t: sum(bool(r["others"]) for r in rows) for t, rows in trial.items()}
        mean = fmean(v["fraction"] for v in overlap.values())
        out[mode] = dict(
            mean=mean,
            main=overlap["330"]["fraction"],
            shared=overlap,
            series=series,
            swaps=trial,
            other_chapters_changed=others,
        )
        print(
            family,
            mode,
            [round(x["fraction"], 3) for x in overlap.values()],
            round(mean, 3),
            list(others.values()),
        )
        for mask, r in series.items():
            print(
                mask,
                list(r["values"].values()),
                r["total_items"],
                r["total_pairs"],
                versions["330"][mask]["plan"]["seconds"],
            )
    out["supported"] = contrast(out)
    print(family, out["supported"])
    return out


def review():
    data = job.frozen()
    previous = read(ev.prior.ROOT / "comparison.json")
    if previous["proof"]["protocol"] != data["old"]:
        raise ValueError("Incompatible comparison")
    marks = ev.assess.story_evidence.examples(CODE)
    pairs = ev.assess.pairs.pairs(CODE)
    schedule = {}
    for t, states in data["timelines"].items():
        job.ctx.check_resource()
        batch = {}
        for name, row in states.items():
            info = ev.assess.assess(CODE, row["plan"], marks, pairs)
            batch[name] = dict(**info, indices=row["trace"]["path"])
            fam, mask, mode = name.split("_")
            if mode == "exact" and mask in job.EXPORTED:
                key = fam + ("_reverse" if mask == "111" else "")
                if any(previous["timeline"][t][key][k] != v for k, v in batch[name].items()):
                    raise ValueError("Changed existing results")
        schedule[t] = batch
    stats = {f: check_family(f, data["timelines"], schedule) for f in job.FAMILIES}
    proof = dict(protocol=digest(data), previous=digest(previous), marks=digest(marks), pairs=digest(pairs))
    save(
        ROOT / "comparison.json",
        dict(
            official=False,
            development=True,
            proof=proof,
            timeline=schedule,
            results=schedule["330"],
            checks=stats,
        ),
    )


def plans330():
    data = job.frozen()
    plans = {k: v["plan"] for k, v in data["timelines"]["330"].items() if k.split("_")[1] in job.EXPORTED}
    if len(plans) != 8:
        raise ValueError("Incomplete export")
    return plans, digest(data)


def export():
    plans, stamp = plans330()
    save(FOLDER / "plans.json", dict(plans=plans, seal=stamp))
    source = job.ctx.pilot.inputs(CODE)[0]
    if file_digest(source) != job.ctx.base.frozen(CODE)["inputs"]["source"]:
        raise ValueError("Changed source")
    index, prior = ev.assess.media.archive(CODE, FOLDER, plans, skip=job.ROOT)
    if any(ev.assess.media.plan.physical(p) not in prior for k, p in plans.items() if k.endswith("_exact")):
        raise ValueError("Missing controls")
    ev.delivery.interview(source, FOLDER, plans, index)


def audit():
    plans, stamp = plans330()
    report = read(ROOT / "comparison.json")
    clips = read(FOLDER / "movies.json")
    if (
        read(FOLDER / "plans.json") != {"plans": plans, "seal": stamp}
        or report["proof"]["protocol"] != stamp
        or set(clips) != set(plans)
    ):
        raise ValueError("Mismatched seals")
    seen = {}
    for key, p in plans.items():
        parent = seen.setdefault(ev.assess.media.plan.physical(p), key)
        if clips[key]["owner"] != parent or clips[parent] != clips[key]:
            raise ValueError("Wrong playback file")
    folder = FOLDER / "unique"
    sets = {k: plans[k] for k in seen.values()}
    save(folder / "plans.json", dict(plans=sets))
    save(folder / "movies.json", {n: clips[n] for n in sets})
    ev.assess.story_evidence.audit(folder, CODE)
    record = read(folder / "evidence.json")
    if record["plan"] != digest(sets) or set(sets) != set(record["results"]):
        raise ValueError("Different playback evidence")
    rows = []
    for k, p in sets.items():
        item = record["results"][k]
        video = item["physical"]
        if (
            abs(p["seconds"] - 330) > job.WIDTH / 100 + 1e-8
            or abs(video["duration"] - p["seconds"]) > 0.08
            or video["sha256"] != clips[k]["sha256"]
            or video["clips"] != 6
            or video["card_max"] > 1e-2
            or not math.isclose(video["video"]["width"] / video["video"]["height"], 16 / 9, abs_tol=1e-4)
            or set(item["evidence"]["complete"]) != set(report["results"][k]["anywhere"]["examples"])
        ):
            raise ValueError("Duration, audio or content mismatch")
        rows.append(video)
    if len({v["sha256"] for v in rows}) != len(rows):
        raise ValueError("Playback duplicated")
    tests = [p for r in rows for p in r["patches"] if p["ncc"] is not None]
    summary = dict(
        different=len(sets),
        generated=sum(FOLDER in Path(clips[k]["path"]).parents for k in sets),
        durations=[r["duration"] for r in rows],
        verified=len(tests),
        min_ncc=min(t["ncc"] for t in tests),
        max_lag_ms=max(abs(t["lag_ms"]) for t in tests),
        words=sum(len(r["word_intersections"]) for r in rows),
    )
    save(
        FOLDER / "summary.json",
        dict(
            code=CODE, summary=summary, report=digest(report), delivery=digest(clips), evidence=digest(record)
        ),
    )
    print(summary)


if __name__ == "__main__":
    commands = dict(review=review, export=export, audit=audit)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=tuple(commands))
    commands[parser.parse_args().step]()
