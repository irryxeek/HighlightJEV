"""A successful switch requires two correct decisions on the same pair of clips."""

from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import story_sense as job
from . import story_sense_control as control

METHODS = (*job.STEMS, "distinct", "longer")


def outcome(chosen, expected):
    if chosen in ("conflict", "skip"):
        return chosen
    if type(chosen) is not int or chosen not in (0, 1):
        raise ValueError("unrecognized answer")
    return "correct" if chosen == expected else "incorrect"


def summarize(rows, method, rule):
    by_pair = {}
    counts = Counter()
    orientation = [Counter(), Counter()]
    for k, row in rows.items():
        name, side = k.rsplit("-", 1)
        side = int(side)
        v = row[rule][method]
        if side not in (0, 1) or row["answer"] != 1 - side:
            raise ValueError("Wrong retained side")
        by_pair.setdefault(name, {})[side] = v["pick"]
        counts[outcome(v["pick"], 1 - side)] += 1
        for i, x in enumerate(v.get("aligned", ())):
            orientation[i][outcome(x, 1 - side)] += 1
    pair_verdict = {}
    for k, pair in by_pair.items():
        if set(pair) != {0, 1}:
            raise ValueError("Unpaired change of context")
        u, v = pair[0], pair[1]
        if (u, v) == (1, 0):
            label = "both"
        elif (u, v) == (0, 1):
            label = "reversed"
        elif type(u) is int and u == v:
            label = "fixed"
        else:
            label = "incomplete"
        pair_verdict[k] = label
    return dict(
        counts=dict(counts),
        paired=pair_verdict,
        pairs=dict(Counter(pair_verdict.values())),
        orientations=list(map(dict, orientation)),
    )


def review():
    responses = control.run("replay")
    inputs = dict(control.records(control.material()))
    if len(inputs) != 16 or responses["rows"].keys() != inputs.keys():
        raise ValueError("Missing control cases")
    rows = {}
    for k, test in inputs.items():
        r = responses["rows"][k]
        ordered = [v["answers"] for v in r["entries"]]
        strict = {m: job.verdict(ordered, m) for m in job.STEMS}
        relative = {m: job.verdict(ordered, m, True) for m in job.STEMS}
        strict.update({m: dict(pick=v) for m, v in r["baselines"].items()})
        rows[k] = dict(**test, answer=1 - int(k[-1]), strict=strict, relative=relative, probs=ordered)
    doc = dict(
        official=False,
        development=True,
        answers=digest(responses),
        program=file_digest(__file__),
        rows=rows,
        cost=responses["cost"],
        strict={m: summarize(rows, m, "strict") for m in METHODS},
        relative={m: summarize(rows, m, "relative") for m in job.STEMS},
    )
    save(control.ROOT / "results.json", doc)
    for mode in ("strict", "relative"):
        for k, s in doc[mode].items():
            print(mode, k, s["counts"], s["pairs"], s["paired"])
    return doc


if __name__ == "__main__":
    review()
