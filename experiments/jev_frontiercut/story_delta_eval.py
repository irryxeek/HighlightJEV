"""Experienced losses, gains and null checks after the two development grids are fixed."""

import argparse
from collections import Counter
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_axes as prior
from . import story_delta as job
from . import story_delta_decide as make
from . import story_evidence, story_factors_eval
from . import story_replace as task
from . import story_replace_eval as earlier
from .local_p01_arms import check_time


def null_class(r):
    labels = [make.label(r["scores"][side]) for side in job.SIDES]
    if labels == ["no", "no"]:
        return "both_no"
    if "yes" in labels:
        return "both_yes" if labels.count("yes") == 2 else "one_yes"
    return "unresolved"


def duplicate_stats(records, kind):
    distinct = {}
    for item in records.values():
        checks = item["duplicate"][kind]
        if len(checks) != 2:
            raise ValueError("Require both duplicates")
        for obs in checks:
            if distinct.setdefault(obs["key"], obs) != obs:
                raise ValueError("Same input yielded different scores")
    return dict(
        total=len(distinct),
        counts=dict(Counter(null_class(obs) for obs in distinct.values())),
        sides={
            side: dict(Counter(make.label(obs["scores"][side]) for obs in distinct.values()))
            for side in job.SIDES
        },
    )


def changes(grid, method):
    return {tag.rsplit("_", 1)[0]: k for tag, k in grid["changed"].items() if tag.endswith("_" + method)}


def selected(grid, method):
    return {
        k: v
        for name, slots in grid["decisions"].items()
        if name.endswith("_" + method)
        for k, v in slots.items()
    }


def stats(grid, method, available):
    rows = selected(grid, method)
    picks = changes(grid, method)
    if rows.keys() != available.keys() or len(picks) != 4:
        raise ValueError("Missing decision")

    def count(keys):
        return dict(Counter(available[k]["difference"]["change"] for k in keys if k is not None))

    accepted = {k for k, x in rows.items() if x["decision"] == "alternate"}
    if not set(picks.values()) - {None} <= accepted:
        raise ValueError("Invalid decision")
    return dict(
        decisions=dict(Counter(v["decision"] for v in rows.values())),
        permitted=count(accepted),
        selected=count(picks.values()),
        picks=picks,
    )


def directional_stats(rows, available):
    counts = {}
    for who, key in [("original", "lost"), ("alternate", "gained")]:
        labels = {}
        for k, row in rows.items():
            outcomes = {item["sides"][who]["label"] for item in row["details"]}
            labels[k] = next(iter(outcomes)) if len(outcomes) == 1 else "disputed"
        counts[who] = {
            what: dict(
                Counter(
                    labels[k] for k, item in available.items() if bool(item["difference"][key]) == present
                )
            )
            for what, present in [("observed", True), ("other", False)]
        }
    return counts


def review(code, grid):
    check_time()
    doc, data = make.prepared(code)
    old = read(prior.ROOT / code / "impact.json")
    older = read(prior.ROOT / code / "plans.json")
    marks = story_evidence.examples(code)
    base = read(task.ROOT / code / "impact.json")
    if (
        old["seal"] != digest(older)
        or old["old_impact"] != digest(base)
        or base["marks"] != digest(marks)
        or old["official"]
    ):
        raise ValueError("Baseline mismatch")
    rows = task.base.sources(code)[0]
    results = {k: story_factors_eval.metrics(code, p, marks) for k, p in grid["plans"].items()}
    available = earlier.support(doc, grid, results, rows, marks)
    if available != old["available"] or any(old["results"][k] != results[k] for k in doc["starts"]):
        raise ValueError("Changed opportunities or starting edits")
    all_methods = {k: stats(older, k, available) for k in ("highlight", "joint")}
    all_methods.update({k: stats(grid, k, available) for k in make.METHODS})
    effects = {}
    physical = {}
    for method, info in all_methods.items():
        source = grid if method in make.METHODS else older
        info["coverage"] = []
        for label, k in info["picks"].items():
            tag = label + "_" + method
            value = story_factors_eval.metrics(code, source["plans"][tag], marks)
            change = earlier.diff(results[label], value)
            if k is None:
                if source["plans"][tag] != doc["starts"][label]:
                    raise ValueError("Unexpected edit")
            elif doc["slots"][k]["base"] != label or change != available[k]["difference"]:
                raise ValueError("Selected interval does not correspond to measured impact")
            if method in make.METHODS:
                effects[tag] = change
                if k is not None:
                    sig = digest(
                        [task.base.physical(doc["starts"][label]), task.base.physical(source["plans"][tag])]
                    )
                    rec = physical.setdefault(sig, dict(difference=change, keys=[], tags=[]))
                    if rec["difference"] != change:
                        raise ValueError("Identical actual edits differ in diagnostic coverage")
                    rec["tags"].append(tag)
                    if k not in rec["keys"]:
                        rec["keys"].append(k)
            elif old["effects"][tag] != change:
                raise ValueError("Historical measurements changed")
            info["coverage"].append(value["whole"])
    for s in job.STEMS:
        if any(
            data["costs"]["real"][s][metric] != old["cost"]["joint"][metric]
            for metric in ["calls", "questions", "visual_tokens"]
        ):
            raise ValueError("Evidence or request count not matched")
    return dict(
        code=code,
        official=False,
        development=True,
        seal=digest(grid),
        previous=digest(old),
        marks=digest(marks),
        available=available,
        results=results,
        effects=effects,
        physical=physical,
        methods=all_methods,
        checks={k: duplicate_stats(data["records"], k) for k in job.STEMS},
        signals={k: directional_stats(selected(grid, k), available) for k in job.STEMS},
        cost=data["costs"],
    )


def audit(code, grid):
    folder, plans = make.delivery(code, grid)
    movies = read(folder / "movies.json")
    canonical = {}
    for tag, p in plans.items():
        info = movies[tag]
        if (
            canonical.setdefault(task.base.physical(p), info)["sha256"] != info["sha256"]
            or file_digest(info["path"]) != info["sha256"]
        ):
            raise ValueError("Video drift")
    story_evidence.audit(folder, code)
    proof = read(folder / "evidence.json")
    stats = [proof["results"][v["owner"]]["physical"] for v in canonical.values()]
    patches = [patch for s in stats for patch in s["patches"]]
    valid = [x for x in patches if x["ncc"] is not None]
    hashes = {v["sha256"] for v in canonical.values()}
    if len(hashes) != len(canonical) or digest(plans) != proof["plan"] or not valid:
        raise ValueError("Unverified evidence")
    out = dict(
        code=code,
        variants=len(plans),
        unique=len(hashes),
        new=sum(folder in Path(v["path"]).parents for v in canonical.values()),
        manifest=digest(movies),
        audit=digest(proof),
        total=len(patches),
        valid=len(valid),
        min_ncc=min(p["ncc"] for p in valid),
        max_lag_ms=max(abs(p["lag_ms"]) for p in valid),
        word_intersections=sum(len(x["word_intersections"]) for x in stats),
    )
    save(folder / "summary.json", out)
    print(code, out)


def run(mode):
    grids = {code: make.select(code) for code in task.prev.CODES}
    for code, grid in grids.items():
        out = review(code, grid)
        save(job.ROOT / code / "impact.json", out)
        print(code, out["checks"], out["signals"])
        for m, r in out["methods"].items():
            print(m, r["decisions"], r["permitted"], r["selected"], r["coverage"], list(r["picks"].values()))
        if mode == "audit":
            audit(code, grid)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("review", "audit"))
    run(cli.parse_args().mode)
