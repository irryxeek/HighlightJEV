"""Match three-topic and fully separate decisions against the same curated five-question runs."""

import argparse

from . import interview_grid_eval as evaluation
from . import story_alone as job

ROOT = job.ROOT
PROTOCOL = job.PROTOCOL
locked = job.locked
base = job.trial.base
FAMILIES = job.FAMILIES
TOPICS = job.TOPICS
CODE = job.source.CODE


def single(data, family):
    slate = [data[family + "_" + topic] for topic in TOPICS]
    rows = []
    for i, items in enumerate(zip(*(r["rows"] for r in slate), strict=True)):
        value = {}
        for topic, item in zip(TOPICS, items, strict=True):
            if item["index"] != i or set(item["scores"]) != {topic}:
                raise ValueError("Chapter and item mismatch")
            value[topic] = item["scores"][topic]
        rows.append(dict(index=i, scores=value))
    costs = {k: sum(r["cost"][k] for r in slate) for k in slate[0]["cost"]}
    return dict(rows=rows, cost=costs)


def scores(current, old):
    pairs = {k: k for k in ("word", "char")}
    out = {k: old["scores"][k] for k in pairs}
    for k in FAMILIES:
        a = base.signals(CODE, current[k]["rows"])
        b = base.signals(CODE, current[k + "_reverse"]["rows"])
        for key, values in [(k, a), (k + "_reverse", b), (k + "_both", job.source.prior.mean_answer(a, b))]:
            pairs[key] = key
            out[key] = old["scores"][key]
            out["three_" + key] = base.role_curves(CODE, values)
        out["single_" + k] = base.role_curves(CODE, base.signals(CODE, single(current, k)["rows"]))
    return out, pairs


def criteria(results):
    if len(results) != 5:
        raise ValueError("Expected five durations")
    return (*results[2], sum(x[0] for x in results))


def improves(new, old):
    first, second = criteria(new), criteria(old)
    return first != second and all(x >= y for x, y in zip(first, second, strict=True))


def delta(x, y, edits):
    a, b = x[0], y[0]
    info = job.trial.compare_questions(x[1]["rows"], y[1]["rows"])
    info["overlap"] = evaluation.assess.overlap(edits[a]["plan"], edits[b]["plan"])
    return info


def compare(table, summary):
    current = locked()
    old = job.trial.old_runs()
    results = {}
    pivot = table["timelines"]["330"]
    for k in FAMILIES:
        joint = (k, old[k])
        reverse = (k + "_reverse", old[k + "_reverse"])
        three = ("three_" + k, current[k])
        reversed_three = ("three_" + k + "_reverse", current[k + "_reverse"])
        alone = ("single_" + k, single(current, k))
        measures = {
            "five_order": delta(joint, reverse, pivot),
            "three_order": delta(three, reversed_three, pivot),
            "vs_single": {p[0]: delta(p, alone, pivot) for p in (joint, reverse, three, reversed_three)},
            "costs": {p[0]: p[1]["cost"] for p in (joint, reverse, three, reversed_three, alone)},
            "support_three": all(improves(summary["three_" + q], summary[q]) for q in (k, k + "_reverse")),
            "support_single": all(improves(summary[alone[0]], summary[q]) for q in (k, k + "_reverse")),
        }
        x, y = measures["five_order"], measures["three_order"]
        measures["stability_three"] = (
            y["average"] < x["average"]
            and len(y["changed_winner"]) <= len(x["changed_winner"])
            and y["overlap"]["matching_slot_seconds"] > x["overlap"]["matching_slot_seconds"]
        )
        for a in ("five_order", "three_order"):
            f = measures[a]
            print(
                k, a, round(f["average"], 6), len(f["changed_winner"]), f["overlap"]["matching_slot_seconds"]
            )
        results[k] = measures
    results["passes"] = {
        key: all(results[k][key] for k in FAMILIES)
        for key in ("support_three", "support_single", "stability_three")
    }
    print(results["passes"], flush=True)
    return results


if __name__ == "__main__":
    from . import story_alone_plan as this

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("plan", "review", "export", "audit"))
    evaluation.run(this, parser.parse_args().step)
