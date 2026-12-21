"""Read the new first-pass replies with exactly the old second pass, no references."""

import argparse

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_release as release
from . import p01_rim as trial

job = trial.job
eq = trial.eq
ROOT = trial.ROOT


def freeze():
    meta, obs, runs = trial.locked()
    previous, _ = release.locked()
    _, answers = job.locked()
    pool = read(trial.depth.ROOT / "plans.json")
    stock = release.inputs()[-1]
    for name, plan in previous["plans"].items():
        stock.setdefault(digest(plan["cuts"]), [release.ROOT.name, name])
    schedules = {}
    plans, aliases, blank = {}, {}, []
    for seed, run in runs.items():
        seq = run["responses"]
        order = sorted(range(1, 725), key=lambda i: (-eq.margin(seq[i]), i))
        groups = {}
        table = answers["runs"]["outcome"]["table"]
        for n in trial.depth.BUDGETS:
            scores = trial.depth.prior.mask(726, table, order[:n])
            priority = eq.choose(obs, scores, 17)[1]["priority"]
            if n == 724 and priority != pool["decisions"][seed]["724"]["priority"]:
                raise ValueError("Different unlimited result")
            groups[str(n)] = priority
        extra = sorted(i for i in order if release.decision(seq[i]) == "yes")
        kept = [i for i in extra if release.decision(table[str(i)]["p"]) == "yes"]
        plan = eq.arms.plan(obs, kept)
        sig = digest(plan["cuts"])
        schedules[seed] = dict(order=order, priority=groups, extra=extra, open=plan)
        if not kept:
            blank.append(seed)
        elif sig in stock:
            aliases[seed] = stock[sig]
        else:
            plans[seed] = plan
            stock[sig] = [ROOT.name, seed]
        print(seed, "review", len(extra), "kept", len(kept), "seconds", plan["seconds"], aliases.get(seed))
    doc = dict(
        source=digest(meta),
        program=file_digest(__file__),
        answers=digest(runs),
        baseline=digest(previous),
        schedules=schedules,
        aliases=aliases,
        plans=plans,
        empty=blank,
    )
    save(ROOT / "plans.json", doc)
    save(ROOT / "lock.json", dict(plans=digest(doc)))


def locked():
    meta, obs, runs = trial.locked()
    previous, _ = release.locked()
    doc = read(ROOT / "plans.json")
    if (
        digest(meta) != doc["source"]
        or digest(previous) != doc["baseline"]
        or file_digest(__file__) != doc["program"]
        or digest(runs) != doc["answers"]
        or read(ROOT / "lock.json") != dict(plans=digest(doc))
    ):
        raise ValueError("Rim-only plan changed")
    return doc, obs, runs


def export():
    doc, _, _ = locked()
    if doc["plans"]:
        src = eq.pilot.inputs("P01")[0]
        if file_digest(src) != read(release.ROOT / "plans.json")["seal"]["source"]:
            raise ValueError("Unexpected movie")
        eq.rev.export(src, doc["plans"], ROOT, workers=2)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("plan", "export"))
    if p.parse_args().mode == "plan":
        freeze()
    else:
        export()
