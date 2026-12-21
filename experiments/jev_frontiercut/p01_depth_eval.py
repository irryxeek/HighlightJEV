"""Audit continuous coverage on a fixed P01 edit list. No render, matcher or additional model."""

from collections import Counter
from statistics import fmean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import p01_depth as trial
from . import p01_shortlist_eval as baseline

ROOT = trial.ROOT
job = trial.job


def lookup(events, obs):
    members = {}
    for i in range(1, len(obs) - 1):
        s, t = obs[i]["start"] - 3, obs[i]["end"] + 1.5
        if t - s != 9.5:
            raise ValueError("Incompatible duration")
        members[i] = {
            "core": {e["id"] for e in events if obs[i]["start"] <= e["action_s"] < obs[i]["end"]},
            **{
                k: {e["id"] for e in events if baseline.geom.cover(e, s, t, strict)}
                for k, strict in [("phases", False), ("whole", True)]
            },
        }
    return members


def tally(selected, n, marks, negative):
    ids = selected[:n]
    if len(ids) != n or any(abs(i - j) < 2 for k, i in enumerate(ids) for j in ids[k + 1 :]):
        raise ValueError("Invalid cut list")
    active = [i for i in ids if i not in negative]
    if active != ids[: len(active)]:
        raise ValueError("Nonmonotonic acceptance")

    def collect(cuts, k):
        return sorted(set().union(*(marks[i][k] for i in cuts)))

    return dict(
        kept=sorted(ids),
        whole=collect(ids, "whole"),
        phases=collect(ids, "phases"),
        active=sorted(active),
        positive=collect(active, "phases"),
        forced=n - len(active),
    )


def controls(rows, n, marks, neg, actual):
    if not rows:
        return None
    series = [tally(p, n, marks, neg) for p in rows]
    values = [len(s["phases"]) for s in series]
    return dict(
        n=len(values),
        mean=fmean(values),
        peak=max(values),
        as_good=sum(v >= len(actual["phases"]) for v in values),
        positive=fmean(len(s["positive"]) for s in series),
        forced=fmean(s["forced"] for s in series),
        hist={str(k): v for k, v in Counter(values).items()},
    )


def robust(diffs):
    if len(diffs) != 3:
        raise ValueError("Need the three additional partial passes")
    return min(diffs) >= 0 and sum(d > 0 for d in diffs) >= 2


def main():
    job.old.check_resource()
    data, obs = trial.locked()
    ref = read(baseline.audit.BASE / "reference/strict.json")
    old = read(job.ROOT / "comparison.json")
    if (
        ref["input_sha256"] != data["seal"]["source"]
        or old["reference"] != digest(ref)
        or len(ref["events"]) != 20
    ):
        raise ValueError("Wrong local comparison")
    marks = lookup(ref["events"], obs)
    neg = set(data["nonpositive"])
    grid = {}
    for method, seq in data["order"].items():
        job.old.check_resource()
        tab = {}
        for b in trial.BUDGETS:
            pool = seq[:b]
            current = data["decisions"][method][str(b)]
            accepted = sorted(set().union(*(marks[i]["core"] for i in pool)))
            tab[str(b)] = row = dict(accepted=accepted)
            for n in trial.eq.BUDGETS:
                base = tally(current["priority"], n, marks, neg)
                key = ("all" if b == 724 else method) + "_outcome_" + str(n)
                if b in (111, 724) and key in old["stats"]:
                    past = old["stats"][key]
                    if (
                        any(past[k] != base[k] for k in ["whole", "phases", "forced"])
                        or past["accepted"] != accepted
                    ):
                        raise ValueError("Does not reproduce earlier geometry")
                row[str(n)] = dict(**base, shifts=controls(current["displaced"], n, marks, neg, base))
        grid[method] = tab
        print(
            method,
            [
                "%s/%s/%s/%s"
                % (len(x["accepted"]), len(x["8"]["phases"]), len(x["17"]["phases"]), x["17"]["forced"])
                for x in tab.values()
            ],
        )
    criteria = {}
    for mode in job.prior.SEEDS:
        diffs = [
            len(grid[mode][str(b)]["17"]["phases"]) - len(grid["generic"][str(b)]["17"]["phases"])
            for b in trial.EXTENSIONS
        ]
        criteria[mode] = dict(diffs=diffs, robust=robust(diffs))
    print(criteria)
    save(
        ROOT / "comparison.json",
        dict(
            official=False,
            known=True,
            geometry_only=True,
            source=digest(data),
            prior=digest(old),
            reference=digest(ref),
            grid=grid,
            criteria=criteria,
        ),
    )


if __name__ == "__main__":
    main()
