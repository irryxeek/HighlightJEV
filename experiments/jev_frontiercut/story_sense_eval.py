"""Inspect the two sealed edit grids without changing choices, ranges or benchmark criteria."""

import argparse
from collections import Counter
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_delta_eval as previous
from . import story_evidence, story_factors_eval
from . import story_replace as task
from . import story_replace_eval as earlier
from . import story_sense_cut as cut
from . import story_sense_decide as make
from . import story_sense_facts as facts
from .local_p01_arms import check_time


def effect(a, b, code):
    if code == "P08":
        return dict(plot=b["count"] - a["count"])
    return {
        dim: [y - x for x, y in zip(a[dim]["counts"], b[dim]["counts"], strict=True)]
        for dim in ("chapter", "anywhere")
    }


def review(code, grid):
    check_time()
    sealed = read(cut.ROOT / "locked.json")
    if (
        set(sealed) != set(cut.CODES)
        or any(digest(read(cut.ROOT / c / "plans.json")) != sealed[c] for c in sealed)
        or sealed[code] != digest(grid)
    ):
        raise ValueError("Both edit grids must be fixed")
    doc = task.locked(code)
    raw = read(cut.ROOT / code / "observed.json")
    marks = story_evidence.examples(code)
    old, historic = facts.old(code, marks)
    rows = task.base.sources(code)[0]
    results = {tag: story_factors_eval.metrics(code, p, marks) for tag, p in grid["plans"].items()}
    available = earlier.support(doc, grid, results, rows, marks)
    if (
        digest(raw) != grid["record"]
        or available != old["available"]
        or any(old["results"][k] != results[k] for k in doc["starts"])
    ):
        raise ValueError("Inputs, edits or measures changed")
    grouped = {tag: facts.record(code, p, marks) for tag, p in grid["plans"].items()}
    by_slot = {}
    for key, rec in available.items():
        v = doc["slots"][key]
        tag = v["base"]
        start = doc["starts"][tag]
        after = task.replace(rows[v["arm"]], start, v["index"], v["alternate"])
        candidate = facts.record(code, after, marks)
        by_slot[key] = dict(
            before=grouped[tag],
            after=candidate,
            delta=effect(grouped[tag], candidate, code),
            difference=rec["difference"],
            identity=digest([task.base.physical(start), task.base.physical(after)]),
        )
    edits = {}
    stats = {}
    effects = {}
    for m in make.METHODS:
        r = previous.stats(grid, m, available)
        items = previous.selected(grid, m)
        coverage = []
        for base, k in r["picks"].items():
            tag = base + "_" + m
            change = earlier.diff(results[base], results[tag])
            if k is None:
                if grid["plans"][tag] != doc["starts"][base]:
                    raise ValueError("Unexpected edit")
            else:
                d = by_slot[k]
                if d["after"] != grouped[tag] or d["difference"] != change or doc["slots"][k]["base"] != base:
                    raise ValueError("Wrong change")
                edit = edits.setdefault(d["identity"], dict(keys=[], tags=[], change=change))
                if edit["change"] != change:
                    raise ValueError("Same physical swap evaluated differently")
                edit["tags"].append(tag)
                if k not in edit["keys"]:
                    edit["keys"].append(k)
            effects[tag] = change
            coverage.append(results[tag]["whole"])
        r["coverage"] = coverage
        r["audit"] = {
            label: dict(
                Counter(
                    items[k]["decision"] for k, v in available.items() if v["difference"]["change"] == label
                )
            )
            for label in ("improved", "worse", "same", "substitution")
        }
        stats[m] = r
    out = dict(
        development=True,
        official=False,
        code=code,
        marks=digest(marks),
        prior=digest(old),
        seal=digest(grid),
        program=file_digest(__file__),
        cost=raw["cost"],
        historic=historic,
        groups=grouped,
        available=by_slot,
        stats=stats,
        physical=edits,
        effects=effects,
    )
    save(cut.ROOT / code / "impact.json", out)
    print(code, len(edits), "distinct edits", raw["cost"])
    for m, r in stats.items():
        print(m, r["decisions"], r["permitted"], r["selected"], r["coverage"], list(r["picks"].values()))
    return out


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


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("review", "audit"))
    args = cli.parse_args()
    grids = make.lock_both()
    for code, grid in grids.items():
        review(code, grid)
        if args.mode == "audit":
            audit(code, grid)
