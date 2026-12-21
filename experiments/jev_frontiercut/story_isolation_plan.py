"""Paired question-order and full-attention mode test on P05."""

import argparse
from statistics import fmean

from . import interview_grid_eval as evaluation
from . import story_isolation as job

ROOT = job.ROOT
PROTOCOL = job.PROTOCOL
locked = job.locked
base = job.job.base
TOPICS = tuple(base.p05_edit.TOPICS)
FAMILIES = ("auto", "manual")


def arm(runs, family):
    return base.signals(job.CODE, runs[family]["rows"])


def scores(current, old):
    output, controls = {}, {}
    for k in FAMILIES:
        a = arm(current, k)
        b = arm(current, k + "_reverse")
        weights = {k: a, k + "_reverse": b, k + "_both": job.prior.mean_answer(a, b)}
        for mode, values in weights.items():
            controls[mode] = mode
            output[mode] = old["scores"][mode]
            output["blocks_" + mode] = base.role_curves(job.CODE, values)
    return output, controls


def old_runs():
    runs, _ = job.job.locked()
    return dict(runs, manual=job.job.span.locked()[0]["runs"]["manual"])


def compare_questions(first, last):
    if len(first) != len(last) or not first:
        raise ValueError("Unpaired responses")
    changes = []
    deltas = {k: [] for k in TOPICS}
    status = dict.fromkeys(TOPICS, 0)
    for a, b in zip(first, last, strict=True):
        if a["index"] != b["index"]:
            raise ValueError("Misaligned candidates")
        for key in TOPICS:
            pa, pb = (x["scores"][key] for x in (a, b))
            deltas[key].append(abs(pa["yes"] - pb["yes"]))
            status[key] += int(max(pa, key=pa.get) != max(pb, key=pb.get))
        owners = [max(TOPICS, key=lambda k: r["scores"][k]["yes"]) for r in (a, b)]
        if owners[0] != owners[1]:
            changes.append(a["index"])
    return dict(
        n=len(first),
        average=fmean(value for d in deltas.values() for value in d),
        by_topic={k: fmean(v) for k, v in deltas.items()},
        changed_winner=changes,
        changed_label=status,
    )


def noninferior(new, old):
    return all(x >= y for x, y in zip(new[2], old[2], strict=True)) and sum(row[0] for row in new) >= sum(
        row[0] for row in old
    )


def compare(controls, summary):
    current = locked()
    archive = old_runs()
    results = {}
    pivot = controls["timelines"]["330"]
    for family in FAMILIES:
        info = {}
        for tag, runs in [("", archive), ("blocks_", current)]:
            a, b = family, family + "_reverse"
            changes = compare_questions(runs[a]["rows"], runs[b]["rows"])
            changes["overlap"] = evaluation.assess.overlap(pivot[tag + a]["plan"], pivot[tag + b]["plan"])
            changes["forward_s"] = [runs[x]["cost"]["forward_s"] for x in (a, b)]
            changes["elapsed_s"] = [runs[x]["cost"]["elapsed_s"] for x in (a, b)]
            print(
                family,
                tag or "shared",
                round(changes["average"], 6),
                len(changes["changed_winner"]),
                changes["overlap"]["matching_slot_seconds"],
                flush=True,
            )
            info["blocks" if tag else "original"] = changes
        a, b = info["original"], info["blocks"]
        info["stable"] = (
            b["average"] < a["average"]
            and len(b["changed_winner"]) <= len(a["changed_winner"])
            and b["overlap"]["matching_slot_seconds"] > a["overlap"]["matching_slot_seconds"]
        )
        info["preserved"] = all(
            noninferior(summary["blocks_" + k], summary[k]) for k in (family, family + "_reverse")
        )
        results[family] = info
    results["meets_both"] = all(results[k]["stable"] and results[k]["preserved"] for k in FAMILIES)
    print("passes", results["meets_both"])
    return results


if __name__ == "__main__":
    from . import story_isolation_plan as this

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("plan", "review", "export", "audit"))
    evaluation.run(this, parser.parse_args().step)
