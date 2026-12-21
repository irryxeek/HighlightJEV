"""Compare closed ballots with the missing source intervals, after both sources are locked."""

from collections import Counter
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.contracts import digest

from . import story_restore as task
from . import story_restore_decide as decide

LABELS = ("original", "alternate")
OUTCOMES = ("both", "opposite", "same", "unresolved")


def source_match(slot, obs):
    left = obs[slot["before"][0]]["end"]
    right = obs[slot["after"][0]]["start"]
    choices = [k for k in LABELS if left <= obs[slot[k][0]]["start"] < obs[slot[k][0]]["end"] <= right]
    if len(choices) != 1:
        raise ValueError("Need one intervening candidate")
    return choices[0]


def judge(answer, target):
    if target not in LABELS:
        raise ValueError("Unexpected reference")
    if answer not in LABELS:
        if answer not in ("abstain", "disputed"):
            raise ValueError("Unknown choice")
        return "unresolved"
    return "correct" if answer == target else "wrong"


def group(rows, targets):
    if len(rows) != 2 or len(targets) != 2 or set(targets) != set(LABELS):
        raise ValueError("Unbalanced context pair")
    decisions = [x["decision"] for x in rows]
    individual = [judge(ans, t) for ans, t in zip(decisions, targets, strict=True)]
    if "unresolved" in individual:
        outcome = "unresolved"
    elif decisions[0] == decisions[1]:
        outcome = "same"
    elif individual == ["correct", "correct"]:
        outcome = "both"
    else:
        outcome = "opposite"
    indexed = dict(zip(targets, rows, strict=True))
    gap = indexed["original"]["preference"] - indexed["alternate"]["preference"]
    return dict(group=outcome, slots=individual, shift=gap, answers=decisions)


def tally(pairs):
    counts = Counter(p["group"] for p in pairs)
    singles = Counter(v for p in pairs for v in p["slots"])
    shifts = [p["shift"] for p in pairs]
    return dict(
        groups={k: counts[k] for k in OUTCOMES},
        positions={k: singles[k] for k in ("correct", "wrong", "unresolved")},
        unresolved_reasons=dict(Counter(v for p in pairs for v in p["answers"] if v not in LABELS)),
        positive=sum(s > 1e-12 for s in shifts),
        negative=sum(s < -1e-12 for s in shifts),
        mean_shift=mean(shifts),
    )


def paired(a, b):
    pairs = list(zip(a, b, strict=True))
    return dict(
        gain=[
            i for i, (left, right) in enumerate(pairs) if left["group"] != "both" and right["group"] == "both"
        ],
        loss=[
            i for i, (left, right) in enumerate(pairs) if left["group"] == "both" and right["group"] != "both"
        ],
        exact=sum(left["answers"] == right["answers"] for left, right in pairs),
    )


def assess(code, grid):
    task.check_time()
    obs = task.inputs(code)
    folder = task.ROOT / code
    responses = task.axes.unseal(folder / "record.json")
    if grid["source"] != digest(responses):
        raise ValueError("Decision archive changed")
    slots = list(task.positions(len(obs)))
    targets = [source_match(v, obs) for v in slots]
    if len(grid["decisions"]) != len(slots) or len(slots) % 2:
        raise ValueError("Missing decisions")
    comparisons = {}
    for method in decide.METHODS:
        rows = [v[method] for v in grid["decisions"]]
        pairs = [group(rows[i : i + 2], targets[i : i + 2]) for i in range(0, len(rows), 2)]
        comparisons[method] = dict(summary=tally(pairs), pairs=pairs)
    gains = {
        m: paired(comparisons[m]["pairs"], comparisons["restore"]["pairs"])
        for m in decide.METHODS
        if m != "restore"
    }
    for k in range(0, len(slots), 2):
        if any(slots[k][v] != slots[k + 1][v] for v in LABELS):
            raise ValueError("Alternatives must match across the two contexts")
    report = dict(
        official=False,
        development=True,
        code=code,
        grid=digest(grid),
        targets=targets,
        methods=comparisons,
        paired_vs_restore=gains,
        costs=responses["costs"],
    )
    save(folder / "audit.json", report)
    return report


def run():
    grids = {code: decide.build(code) for code in task.axes.task.prev.CODES}
    for code, grid in grids.items():
        result = assess(code, grid)
        for method, row in result["methods"].items():
            print(code, method, row["summary"])


if __name__ == "__main__":
    run()
