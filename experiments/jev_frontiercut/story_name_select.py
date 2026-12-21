"""Recover probability for the same physical edit over a complete letter by playback factorial."""

from collections import Counter
from statistics import fmean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_name as experiment

prior = experiment.prior
trial = experiment.trial
ROOT = experiment.ROOT


def vote(prob, order, view):
    """The task calls letter A 'first' even when A plays last."""
    if order not in experiment.LABELS or view not in trial.VIEWS:
        raise ValueError("Unknown name or playback order")
    margin, direction = prior.support(prob)
    by_order = 1 if order == "AB" else -1
    by_item = by_order * (1 if view == "first" else -1)
    return dict(
        letter=direction,
        slot=direction * by_order,
        content=direction * by_item,
        margin=margin * by_item,
        late=-margin * by_order,
        b=-margin,
        abstain=prob["abstain"],
    )


def change(x, y):
    if not x["slot"] * y["slot"]:
        return "abstain"
    if x["slot"] == y["slot"]:
        return "play_first" if x["slot"] > 0 else "play_last"
    if x["letter"] != y["letter"]:
        raise ValueError("Inconsistent relabelling")
    return "label_A" if x["letter"] > 0 else "label_B"


def pattern(rows):
    if len(rows) != 4:
        raise ValueError("Missing level")
    if any(not x["slot"] for x in rows):
        return "abstain"
    for k, items in [
        ("content", ("edit_A", "edit_B")),
        ("slot", ("play_first", "play_last")),
        ("letter", ("label_A", "label_B")),
    ]:
        if len({x[k] for x in rows}) == 1:
            return items[int(rows[0][k] < 0)]
    return "mixed"


def summarize(rows):
    if not rows:
        raise ValueError("No answers")
    return dict(
        n=len(rows),
        lead=dict(
            Counter("left" if r["slot"] > 0 else "right" if r["slot"] < 0 else "abstain" for r in rows)
        ),
        mean_last=fmean(r["late"] for r in rows),
        mean_B=fmean(r["b"] for r in rows),
        mean_abstain=fmean(r["abstain"] for r in rows),
    )


def compare(old, extra):
    sequence = {}
    for v in trial.VIEWS:
        sequence[v] = {
            label: vote((old[v] if label == "AB" else extra[v + "_BA"])["p"], label, v)
            for label in experiment.LABELS
        }
    changes = {k: change(r["AB"], r["BA"]) for k, r in sequence.items()}
    vectors = [r for row in sequence.values() for r in row.values()]
    ab, ba = [fmean(r[label]["margin"] for r in sequence.values()) for label in experiment.LABELS]
    return dict(
        traces=sequence,
        changes=changes,
        pattern=pattern(vectors),
        scores=dict(AB=ab, BA=ba, balanced=(ab + ba) / 2),
    )


def blind(sources, old, extra):
    pairs, self_checks = {}, {}
    for k in sources["pairs"]:
        pairs[k] = compare(old[k], extra[k])
    for k in sources["self"]:
        checks = {label: vote(extra[k]["first_" + label]["p"], label, "first") for label in experiment.LABELS}
        self_checks[k] = dict(traces=checks, change=change(checks["AB"], checks["BA"]))
    stats = dict(
        positions=dict(Counter(row["pattern"] for row in pairs.values())),
        changes=dict(Counter(val for row in pairs.values() for val in row["changes"].values())),
        null=dict(Counter(row["change"] for row in self_checks.values())),
        votes={
            label: summarize([r["traces"][v][label] for r in pairs.values() for v in trial.VIEWS])
            for label in experiment.LABELS
        },
        repeat={
            label: summarize([r["traces"][label] for r in self_checks.values()])
            for label in experiment.LABELS
        },
    )
    return pairs, self_checks, stats


def rank(menu, pairs, mode):
    # Keep one canonical implementation of the tournament and its tie-breaker.
    flat = {k: dict(scores={j: r["scores"][mode] for j in prior.MODES}) for k, r in pairs.items()}
    out = prior.tournament(menu, flat)
    if out["used"] != sorted(flat):
        raise ValueError("Wrong versions")
    return dict(choices=out["choices"]["both"], scores=out["scores"]["both"])


def freeze():
    experiment.ctx.check_resource()
    meta, ans = experiment.locked()
    _, old, orig = prior.frozen()
    menu = trial.policy.frozen()[0]["menus"]["330"]
    pairs, self_checks, stats = blind(meta, old, ans["records"])
    if any(v["scores"]["AB"] != orig["decisions"][k]["scores"]["both"] for k, v in pairs.items()):
        raise ValueError("Old answer not recovered")
    times = {name: rank(menu, pairs, name) for name in ("AB", "BA", "balanced")}
    baseline = orig["phases"]["330"]
    if times["AB"] != dict(choices=baseline["choices"]["both"], scores=baseline["scores"]["both"]):
        raise ValueError("Original selection lost")
    data = dict(
        meta=digest(meta),
        answers=digest(ans),
        code=file_digest(__file__),
        old=digest(orig),
        ranks=times,
        pairs=pairs,
        contrasts=self_checks,
        stats=stats,
    )
    save(ROOT / "plans.json", data)
    save(ROOT / "lock.json", dict(plans=digest(data)))
    print(stats)
    print({k: v["choices"] for k, v in times.items()})


def frozen():
    meta, ans = experiment.locked()
    data = read(ROOT / "plans.json")
    if (
        data["meta"] != digest(meta)
        or data["answers"] != digest(ans)
        or data["code"] != file_digest(__file__)
        or read(ROOT / "lock.json") != dict(plans=digest(data))
    ):
        raise ValueError("Experiment changed")
    return data


if __name__ == "__main__":
    freeze()
