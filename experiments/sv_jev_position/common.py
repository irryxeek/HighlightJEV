"""Shared scoring interface for selecting events. All choices have frozen boundaries."""

import math
from pathlib import Path

import numpy as np
from sv_jev_direct.sanity import recount
from sv_jev_direct.score_reel import difference
from sv_jev_direct.slate import roster
from sv_joint_transfer.controls import load_modern, plan_for
from sv_joint_transfer.schedules import validate
from sv_joint_videojev.evaluate import paired
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.overlap import TRUTH_SHA

from .panels import BASE, IDS, ROOT


def ordered(g):
    return dict(zip(IDS, sorted(g["events"], key=lambda e: e["core_start"]), strict=True))


def picked(g):
    return "".join(sorted(k for k, v in ordered(g).items() if v["rank"] <= 3))


def best(g, values):
    events = ordered(g)
    if set(values) != set(IDS) or not all(math.isfinite(x) for x in values.values()):
        raise ValueError("Need a finite value for each identity")
    return "".join(sorted(sorted(IDS, key=lambda k: (-values[k], events[k]["rank"]))[:3]))


def freeze(key, stage, choices, source, proof):
    games = roster(stage)
    output = {}
    if set(choices) != {g["vid"] for g in games}:
        raise ValueError("Incomplete predictions")
    modes = set(next(iter(choices.values())))
    for g in games:
        v = g["vid"]
        scores = load_modern(g)
        ev = ordered(g)
        plans = {"detector": plan_for(g["events"], scores, "sum_three")}
        if set(choices[v]) != modes or "detector" in modes:
            raise ValueError("Inconsistent arms")
        for name, selection in choices[v].items():
            if len(selection) != 3 or len(set(selection)) != 3 or not set(selection) <= set(IDS):
                raise ValueError("Invalid decisions")
            plan = plan_for([ev[k] for k in selection], scores, "sum_three")
            validate(g, plan, False)
            if plan["seconds"] != 30 or len(plan["clips"]) != 3:
                raise ValueError("Invalid time budget")
            plans[name] = plan
        output[v] = dict(source=g["source_video_id"], end=g["eval_end"], plans=plans)
    save(ROOT / f"{key}_edl.json", output)
    save(
        BASE / f"{key}_seal.json",
        dict(
            stage=stage,
            inputs=digest(games),
            choices=digest(choices),
            edl=digest(output),
            code=file_digest(Path(source)),
            evaluator=file_digest(__file__),
            labels=False,
            proof=proof,
        ),
    )


def assess(key, source, extras=()):
    seal = read(BASE / f"{key}_seal.json")
    edls = read(ROOT / f"{key}_edl.json")
    if (
        seal["edl"] != digest(edls)
        or seal["code"] != file_digest(Path(source))
        or seal["labels"]
        or seal["evaluator"] != file_digest(__file__)
    ):
        raise ValueError("Edited plans or measure code")
    from svh_montage32_evaluate import TRUTH, runs, score

    if file_digest(TRUTH) != TRUTH_SHA:
        raise ValueError("Changed GT")
    truth = {e["vid"]: e["saliency_scores"] for e in read(TRUTH)}
    n = len(edls)
    stats = {}
    draws = np.random.default_rng(20261216).integers(0, n, (10000, n))
    for v, item in sorted(edls.items()):
        labels = truth[v]
        t = runs(labels, item["end"])
        stats[v] = {}
        for k, edl in item["plans"].items():
            clips = edl["clips"]
            official = score(clips, t)
            val = recount(clips, labels)
            if any(official[k] != x for k, x in val.items() if k != "events"):
                raise ValueError("Incorrect per-second score")
            stats[v][k] = val
    totals = {
        k: {
            field: sum(m[k][field] for m in stats.values())
            for field in ("hit_seconds", "seconds", "complete", "hit")
        }
        for k in next(iter(stats.values()))
    }
    changes = {}
    for a, b in [*((k, "detector") for k in totals if k != "detector"), *extras]:
        diff = [m[a]["hit_seconds"] - m[b]["hit_seconds"] for m in stats.values()]
        details = [difference(m[a], m[b]) for m in stats.values()]
        if any(x["changed_cuts"] for x in details):
            raise ValueError("Changed boundaries")
        changes[f"{a}-{b}"] = dict(
            **paired(diff, draws),
            swaps=sum(x["new_events"] for x in details),
            moved=sum(x["new_events"] > 0 for x in details),
        )
    save(ROOT / f"{key}_outcomes.json", stats)
    save(
        BASE / f"{key}_metrics.json",
        dict(n=n, seal=digest(seal), results=digest(stats), arms=totals, changes=changes),
    )
    print({k: (r["hit_seconds"], r["complete"], r["hit"]) for k, r in totals.items()})
