"""Render after both task grids are frozen. Reuse matching media including the chapter cards."""

import argparse
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_link_plan as plan
from . import story_matched as job
from .local_p01_arms import check_time


def archive(code, target, requested, *, skip=job.ROOT):
    candidates = {plan.physical(p) for p in requested.values()}
    items = {}
    previous = {}
    sources = [job.choice.DEST.parent]
    for folder in (
        sorted(sources[0].glob(f"*/{code}/movies.json"))
        + sorted(sources[0].glob(f"*/{code}/delivery/movies.json"))
        + sorted(sources[0].glob(f"*/*/{code}/delivery/movies.json"))
    ):
        if skip in folder.parents:
            continue
        for rec in read(folder).values():
            if not isinstance(rec, dict) or "path" not in rec:
                continue
            path = Path(rec["path"])
            side = path.with_suffix(".mp4.json")
            if not side.is_file():
                continue
            meta = read(side)
            if code == "P05" and "plan" not in meta or code == "P08" and "cuts" not in meta:
                continue
            prior = meta["plan"] if code == "P05" else dict(cuts=meta["cuts"])
            key = plan.physical(prior)
            if key not in candidates or key in items:
                continue
            if not (rec["sha256"] == meta["output_sha256"] == file_digest(path)):
                raise ValueError("Prior media drift")
            items[key] = rec
            previous[key] = prior
    index = target / "reuse"
    save(index / "plans.json", dict(plans=previous))
    save(index / "movies.json", items)
    return index, previous


def delivery(code):
    locked = {task: job.frozen(task) for task in job.CODES}
    folder = job.ROOT / code / "delivery"
    plans = locked[code]["plans"]
    save(folder / "plans.json", dict(plans=plans, seal=digest(locked)))
    return folder, plans


def export(code):
    check_time()
    folder, plans = delivery(code)
    source = job.pilot.inputs(code)[0]
    if file_digest(source) != job.frozen(code)["inputs"]["source"]:
        raise ValueError("Source changed")
    index, prior = archive(code, folder, plans)
    actual = {name: prior.get(plan.physical(p), p) for name, p in plans.items()}
    print(code, len(set(map(plan.physical, plans.values())) - prior.keys()), "new videos", flush=True)
    job.choice.export(code, source, actual, folder, reuse=[index])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("code", choices=job.CODES)
    export(p.parse_args().code)
