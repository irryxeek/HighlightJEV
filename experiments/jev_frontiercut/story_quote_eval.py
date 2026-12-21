"""Compare location choices against the transcript, without treating location as an editing score."""

import itertools
from collections import Counter
from statistics import fmean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_quote as job

TRUTH = {"inside": "yes", "before": "no", "after": "no", "absent": "unclear"}


def exact(text, phrase):
    """Independent word-by-word check, including overlapping matches."""
    words = job.clean(phrase).split()
    if not words:
        raise ValueError("Empty quote")
    hits = []
    for place, block in text.items():
        tokens = job.clean(block).split()
        hits.extend(place for i in range(len(tokens) - len(words) + 1) if tokens[i : i + len(words)] == words)
    if len(hits) > 1 or (hits or ["absent"])[0] != job.classify(text, phrase):
        raise ValueError("Non-unique location")
    return (hits or ["absent"])[0]


def winner(p):
    if (
        set(p) != set(job.CRITERIA)
        or abs(sum(p.values()) - 1) > 1e-5
        or not all(0 <= v <= 1 for v in p.values())
    ):
        raise ValueError("Bad response")
    values = [k for k, v in p.items() if v == max(p.values())]
    return values[0] if len(values) == 1 else "tie"


def describe(rows):
    by_class = {}
    for label in (*TRUTH, "context"):
        group = [
            r
            for r in rows
            if r["truth"] == label or (label == "context" and r["truth"] in ("before", "after"))
        ]
        if not group:
            continue
        by_class[label] = dict(
            n=len(group),
            correct=sum(x["correct"] for x in group),
            calls=dict(Counter(x["call"] for x in group)),
            yes=fmean(x["p"]["yes"] for x in group),
        )
    groups = {k: list(v) for k, v in itertools.groupby(rows, key=lambda r: r["index"])}
    if any(len(r) != 3 or {x["expected"] for x in r} != set(job.CRITERIA) for r in groups.values()):
        raise ValueError("Need one example of each kind per candidate")
    return dict(
        classes=by_class,
        correct=sum(x["correct"] for x in rows),
        n=len(rows),
        unique=len(groups),
        all_correct=sum(all(v["correct"] for v in g) for g in groups.values()),
    )


def changes(old, new):
    if len(old) != len(new):
        raise ValueError("Different sample size")
    out = {}
    for kind in job.CRITERIA:
        flip = [0, 0]
        for a, b in zip(old, new, strict=True):
            if (a["index"], a["phrase"], a["truth"]) != (b["index"], b["phrase"], b["truth"]):
                raise ValueError("Mismatched examples")
            if a["expected"] == kind and a["correct"] != b["correct"]:
                flip[int(a["correct"])] += 1
        out[kind] = dict(fixed=flip[0], broken=flip[1])
    return out


def decide(by_display):
    def values(style):
        scores = by_display[style]["classes"]
        return scores["inside"]["correct"], scores["context"]["calls"].get("yes", 0)

    a, b = values("original")
    c, d = values("marked")
    return d < b and c >= a


def evaluate(code, seal):
    job.ctx.check_resource()
    root = job.ROOT / code
    inputs = read(root / "inputs.json")
    binding = read(job.ctx.ROOT / code / "inputs.json")
    trial = read(root / "answers.json")
    if (
        digest(trial) != seal[code]
        or digest(inputs) != trial["inputs"]
        or digest(binding) != inputs["ctx"]
        or inputs["protocol"] != file_digest(job.PROTOCOL)
        or inputs["implementation"] != file_digest(job.__file__)
        or set(inputs["samples"]) != set(trial["answers"])
    ):
        raise ValueError("Source drift")
    rows = {m: [] for m in job.DISPLAY}
    special = {m: [] for m in job.DISPLAY}
    for tag, s in inputs["samples"].items():
        i = s["index"]
        text = binding["rows"][i]["quoted"]["long"]
        destination = rows if tag.startswith("row") else special
        sample = trial["answers"][tag]
        for label in job.DISPLAY:
            row = sample[label]
            for j, (phrase, probs) in enumerate(zip(s["phrases"], row["probabilities"], strict=True)):
                truth = exact(text, phrase)
                guess = winner(probs)
                destination[label].append(
                    dict(
                        index=i,
                        order=j,
                        phrase=phrase,
                        p=probs,
                        truth=truth,
                        expected=TRUTH[truth],
                        call=guess,
                        correct=guess == TRUTH[truth],
                        key=row["key"],
                    )
                )
    stats = {label: describe(x) for label, x in rows.items()}
    out = dict(
        seal=seal,
        development=True,
        official=False,
        rows=rows,
        special=special,
        results=stats,
        changes={m: changes(rows["original"], rows[m]) for m in job.DISPLAY[1:]},
        proceed=decide(stats),
    )
    save(root / "review.json", out)
    for label, t in stats.items():
        print(
            code,
            label,
            t["unique"],
            t["all_correct"],
            t["correct"],
            {k: [x["n"], x["correct"], x["calls"].get("yes", 0)] for k, x in t["classes"].items()},
            flush=True,
        )
        if special[label]:
            print(
                label, [(x["index"], x["truth"], x["call"], round(x["p"]["yes"], 2)) for x in special[label]]
            )
    return out


if __name__ == "__main__":
    seal = read(job.ROOT / "lock.json")
    assert set(seal) == set(job.ctx.base.CODES)
    output = {c: evaluate(c, seal) for c in job.ctx.base.CODES}
    follow = all(x["proceed"] for x in output.values())
    save(
        job.ROOT / "decision.json",
        dict(registered_next=follow, review={c: digest(x) for c, x in output.items()}),
    )
    print("proceed", follow)
