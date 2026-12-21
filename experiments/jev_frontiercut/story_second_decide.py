"""Rank all permitted P08 replacements and freeze every variant without reading local plot checks."""

import argparse
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_replace as task
from . import story_second as job
from . import story_sense_cut as cut
from . import story_sense_decide as make

POLICIES = ("first", "second", "both")
DELIVERY = job.ROOT / "delivery"


def include(policy, has_second):
    if policy not in POLICIES:
        raise ValueError("Unknown policy")
    if not has_second or policy == "first":
        return (1,)
    return (2,) if policy == "second" else (1, 2)


def strongest(rows):
    candidates = [k for k, x in rows.items() if x["verdict"]["decision"] == "alternate"]
    return min(
        candidates,
        key=lambda k: (-rows[k]["verdict"]["margin"], rows[k]["index"], rows[k]["rank"]),
        default=None,
    )


def grid():
    code = job.CODE
    source = task.locked(code)
    rows = task.base.sources(code)[0]
    prior = read(job.PREVIOUS / "plans.json")
    if prior != make.select(code) or read(cut.ROOT / "locked.json")[code] != digest(prior):
        raise ValueError("Original seal changed")
    data = job.run("replay")
    added = read(job.ROOT / "input.json")["slots"]
    decisions = {}
    for k, r in source["slots"].items():
        if not r["alternate"]:
            continue
        for i in include("both", k in added):
            choices = {}
            for m in make.METHODS:
                if i == 1:
                    obj = prior["decisions"][r["base"] + "_" + m][k].copy()
                    obj.pop("index")
                else:
                    obj = make.decide(added[k], data["records"][k], m)
                choices[m] = obj
            decisions[k + "@" + str(i)] = dict(
                slot=k,
                base=r["base"],
                index=r["index"],
                rank=i,
                alternative=r["alternate"] if i == 1 else added[k]["interval"],
                responses=choices,
            )
    plans = {}
    changes = {}
    for base, start in source["starts"].items():
        for method in make.METHODS:
            for policy in POLICIES:
                key = base + "_" + method + "_" + policy
                local = {
                    k: dict(index=v["index"], rank=v["rank"], verdict=v["responses"][method])
                    for k, v in decisions.items()
                    if v["base"] == base and v["rank"] in include(policy, v["slot"] in added)
                }
                pick = strongest(local)
                plans[key] = start
                if pick is not None:
                    v = decisions[pick]
                    slot = source["slots"][v["slot"]]
                    plans[key] = task.replace(rows[slot["arm"]], start, v["index"], v["alternative"])
                changes[key] = pick
                if policy == "first":
                    old_tag = base + "_" + method
                    k = prior["changed"][old_tag]
                    if (k + "@1" if k else None) != pick or prior["plans"][old_tag] != plans[key]:
                        raise ValueError("P08 control did not replicate")
    if len(plans) != 60 or len(decisions) != 58:
        raise ValueError("Incomplete P08 factorial")
    out = dict(
        code=code,
        script=file_digest(__file__),
        previous=digest(prior),
        record=digest(data),
        proposals=decisions,
        plans=plans,
        changes=changes,
    )
    save(job.ROOT / "plans.json", out)
    save(DELIVERY / "plans.json", dict(code=code, grid=digest(out), plans=plans))
    print("Plans sealed", len(plans), digest(out))
    return out


def export(g):
    code = job.CODE
    if g != read(job.ROOT / "plans.json"):
        raise ValueError("Unexpected plans")
    index, old = make.archive(code, DELIVERY, g["plans"])
    root = job.PREVIOUS / "delivery"
    movies = read(root / "movies.json")
    if digest(movies) != read(root / "summary.json")["manifest"]:
        raise ValueError("Prior movie receipts changed")
    known = {}
    for k, p in read(root / "plans.json")["plans"].items():
        key = task.base.physical(p)
        path = Path(movies[k]["path"])
        if key in old or key in known:
            continue
        if (
            file_digest(path) != movies[k]["sha256"]
            or read(path.with_suffix(".mp4.json"))["cuts"] != p["cuts"]
        ):
            raise ValueError("Video drift")
        known[key] = p
    sources = {**known, **old}
    requested = {k: sources.get(task.base.physical(p), p) for k, p in g["plans"].items()}
    print(len(set(map(task.base.physical, g["plans"].values())) - sources.keys()), "new movies", flush=True)
    task.base.story_choice.export(
        code, task.base.pilot.inputs(code)[0], requested, DELIVERY, reuse=[root, index]
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=["select", "export"])
    args = cli.parse_args()
    g = grid()
    if args.mode == "export":
        export(g)
