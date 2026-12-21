"""Ask the very same rim question without the other three tasks, in both prompt families."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_depth as depth

job = depth.job
eq = job.eq
ROOT = job.ROOT.parent / "rim"
PROTOCOL = Path(__file__).with_name("p01_rim_1221.md")
SEEDS = job.prior.SEEDS


def extract(config):
    tasks = config["questions"]
    if list(tasks) != config["order"] or len(tasks) != 12:
        raise ValueError("Old question order changed")
    out = {key: row for key, row in tasks.items() if key.startswith("rim")}
    if list(out) != ["rim0", "rim1", "rim2"] or {tuple(row["criteria"]) for row in out.values()} != {
        ("yes", "no", "unclear"),
        ("no", "unclear", "yes"),
        ("unclear", "yes", "no"),
    }:
        raise ValueError("Expected all three rotations")
    return out


def original():
    job.old.check_resource()
    locked, _ = depth.locked()
    _, obs, _, _, _ = eq.arms.prepare(Cache(False))
    definitions = {}
    keys = {}
    cache = Cache(False)
    for name in SEEDS:
        cf = read(eq.rev.ROOTS[name] / "inputs.json")
        old = read(eq.rev.ROOTS[name] / "scores.json")["rows"]
        spec = extract(cf)
        if [
            api.request_key(cache.tag, *job.base.request(row, cf["goal"], cf["questions"])) for row in obs
        ] != [v["key"] for v in old]:
            raise ValueError("Earlier requests changed")
        definitions[name] = dict(goal=cf["goal"], questions=spec)
        keys[name] = [api.request_key(cache.tag, *job.base.request(row, cf["goal"], spec)) for row in obs]
    if len(set().union(*keys.values())) != 1452:
        raise ValueError("Repeated or missing requests")
    meta = dict(
        program=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        parent=digest(locked),
        model=cache.tag,
        definitions=definitions,
        keys=keys,
    )
    return meta, obs


def verify():
    meta, obs = original()
    if read(ROOT / "inputs.json") != meta:
        raise ValueError("Different experiment")
    return meta, obs


def measure(name, run):
    meta, obs = verify()
    if run:
        job.old.verify_device()
    cache = Cache(run)
    cfg = meta["definitions"][name]
    spec = {"rim": (None, cfg["questions"]["rim0"]["criteria"])}
    last = 0
    results, stamps = [], []
    for i, row in enumerate(obs):
        last = job.base.timecheck(last)
        args = job.base.request(row, cfg["goal"], cfg["questions"])
        answers, stamp = api.call(cache, *args)
        if list(answers) != list(args[2]) or stamp["key"] != meta["keys"][name][i]:
            raise ValueError("Wrong frames or prior")
        results.append(job.old.pilot.combine(answers, spec)["rim"])
        stamps.append(stamp)
        if i % 75 == 0:
            print(name, i + 1, "/726", cache.added, flush=True)
    if not run and cache.added:
        raise ValueError("New requests during replay")
    save(
        ROOT / (name + ".json"),
        dict(inputs=digest(meta), responses=results, stamps=stamps, cost=trace_summary(stamps)),
    )
    print(name, "new", cache.added, flush=True)


def locked():
    meta, obs = verify()
    runs = {}
    for name in SEEDS:
        arm = read(ROOT / (name + ".json"))
        if (
            arm["inputs"] != digest(meta)
            or [t["key"] for t in arm["stamps"]] != meta["keys"][name]
            or arm["cost"] != trace_summary(arm["stamps"])
            or len(arm["responses"]) != len(obs)
        ):
            raise ValueError("Incomplete or stale observations")
        runs[name] = arm
    return meta, obs, runs


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("prepare", "measure", "replay"))
    p.add_argument("--seed", choices=SEEDS)
    a = p.parse_args()
    if a.mode == "prepare":
        source, _ = original()
        save(ROOT / "inputs.json", source)
        print("fixed", list(source["definitions"]))
    elif a.seed is not None:
        measure(a.seed, a.mode == "measure")
    else:
        p.error("Expected --seed")
