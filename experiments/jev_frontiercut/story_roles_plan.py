"""Ask what an excerpt achieves, then control for the same evidence and model calls."""

import argparse
import math
from statistics import fmean

from . import interview_grid_eval as evaluation
from . import story_roles as job

base = job.base.trial.base
TOPICS = job.base.TOPICS
ROOT = job.ROOT
PROTOCOL = job.PROTOCOL
locked = job.locked
ORDERS = (*job.JOBS, "average")
MODES = ("correct", "swap", "mean", "maximum")


def decisions(current):
    result = {}
    for sequence in job.JOBS:
        data = current[sequence]["rows"]
        if [z["index"] for z in data] != list(range(len(data))):
            raise ValueError("Changed indices")
        result[sequence] = [[z["scores"][key]["yes"] for z in data] for key in job.FIELDS]
    result["average"] = [
        [0.5 * (a + b) for a, b in zip(x, y, strict=True)]
        for x, y in zip(result["forward"], result["reverse"], strict=True)
    ]
    return result


def roles(lines, rule):
    if (
        len(lines) != 2 * len(TOPICS)
        or len(set(map(len, lines))) != 1
        or rule not in MODES
        or any(not 0 <= z <= 1 for x in lines for z in x)
    ):
        raise ValueError("Invalid decision grid")
    table = []
    for lo, hi in zip(lines[::2], lines[1::2], strict=True):
        if rule in ("mean", "maximum"):
            combined = [(a + b) * 0.5 if rule == "mean" else max(a, b) for a, b in zip(lo, hi, strict=True)]
            table.extend([base.ranks(combined)] * 2)
        else:
            table.extend(map(base.ranks, (lo, hi) if rule == "correct" else (hi, lo)))
    return table


def scores(current, old):
    match = {k: k for k in ("auto", "auto_reverse", "auto_both", "small")}
    result = {k: old["scores"][k] for k in match}
    for order, table in decisions(current).items():
        for k in MODES:
            result[order + "_" + k] = roles(table, k)
    return result, match


def success(first, second):
    if len(first) != 5 or len(second) != 5:
        raise ValueError("Unexpected budget count")
    return (
        first[2][1] > second[2][1]
        and first[2][0] >= second[2][0]
        and sum(u[1] for u in first) >= sum(u[1] for u in second)
    )


def compare(table, summary):
    sources = decisions(locked())
    test = {}
    for order, curves in sources.items():
        first = order + "_correct"
        pairs = {}
        for k in [*(order + "_" + m for m in MODES[1:]), "auto_both", "small"]:
            same = evaluation.assess.overlap(
                table["timelines"]["330"][first]["plan"], table["timelines"]["330"][k]["plan"]
            )
            pairs[k] = dict(support=success(summary[first], summary[k]), overlap=same)
        changes = []
        for lo, hi in zip(curves[::2], curves[1::2], strict=True):
            x, y = base.ranks(lo), base.ranks(hi)
            changes.append(
                dict(
                    mean_abs_gap=fmean(abs(a - b) for a, b in zip(lo, hi, strict=True)),
                    rank_gap=fmean(abs(a - b) for a, b in zip(x, y, strict=True)),
                    rank_equal=sum(math.isclose(a, b) for a, b in zip(x, y, strict=True)),
                )
            )
        supported = all(pairs[order + "_" + m]["support"] for m in MODES[1:])
        test[order] = dict(
            by_topic=changes,
            comparisons=pairs,
            matched=supported,
            usable=all(z["support"] for z in pairs.values()),
        )
        print(order, supported, test[order]["usable"], flush=True)
    return test


if __name__ == "__main__":
    from . import story_roles_plan as this

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("plan", "review", "export", "audit"))
    evaluation.run(this, parser.parse_args().step)
