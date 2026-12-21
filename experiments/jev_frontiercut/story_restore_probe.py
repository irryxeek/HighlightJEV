"""Post-hoc checks, leaving both models and the archived editor unchanged."""

from collections import Counter
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_restore as trial
from . import story_restore_decide as decide
from . import story_restore_eval as review


def inset(block, amount):
    if amount not in (0, 1, 3) or len(block["frames"]) != 8:
        raise ValueError("Use one of the fixed offsets on the original eight frames")
    return {**block, "frames": block["frames"][amount : 8 - amount]}


def marginal(pair):
    # Map both layouts back to identities. No comparison to other slots or reference labels.
    direct, reverse = [p["scores"] for p in pair]
    probs = dict(
        original=(direct["first"] + reverse["second"]) / 2,
        alternate=(direct["second"] + reverse["first"]) / 2,
        abstain=(direct["abstain"] + reverse["abstain"]) / 2,
    )
    best, second, _ = sorted(probs, key=probs.get, reverse=True)
    return dict(
        decision=best if probs[best] > probs[second] else "abstain",
        preference=probs["original"] - probs["alternate"],
    )


def build(code):
    trial.check_time()
    root = trial.ROOT / code
    audit = read(root / "audit.json")
    grid = read(root / "choices.json")
    raw = trial.axes.unseal(root / "record.json")
    if digest(grid) != audit["grid"] or grid["source"] != digest(raw):
        raise ValueError("Archive drift")
    obs = trial.inputs(code)
    answers = {}
    for offset in [0, 1, 3]:
        series = []
        for slot in trial.positions(len(obs)):
            blocks = [inset(obs[slot[k][0]], offset) for k in ("before", "original", "alternate", "after")]
            series.append(decide.rules(*blocks)["color"])
        if offset == 0 and series != [v["color"] for v in grid["decisions"]]:
            raise ValueError("Original color results changed")
        answers["color" + str(offset)] = series
    for kind in trial.QUESTIONS:
        rows = [marginal(row[kind]) for row in raw["records"]]
        for new, prev in zip(rows, grid["decisions"], strict=True):
            if prev[kind]["decision"] != "disputed" and new["decision"] != prev[kind]["decision"]:
                raise ValueError("Consistent winner should be preserved")
        answers[kind] = rows
    report = {}
    for name, rows in answers.items():
        targets = audit["targets"]
        pairs = [review.group(rows[t : t + 2], targets[t : t + 2]) for t in range(0, len(rows), 2)]
        reference = audit["methods"]["color" if name.startswith("color") else name]["pairs"]
        responded = Counter(
            new
            for left, right in zip(reference, pairs, strict=True)
            for old, new in zip(left["slots"], right["slots"], strict=True)
            if old == "unresolved"
        )
        if name.startswith("color"):
            offset = int(name[-1])
            spans = [obs[slot[k][0]] for slot in trial.positions(len(obs)) for k in ("original", "alternate")]
            time = mean(
                (x["end"] - x["frames"][7 - offset]["pts"] + x["frames"][offset]["pts"] - x["start"]) / 2
                for x in spans
            )
        else:
            time = None
        report[name] = dict(
            summary=review.tally(pairs),
            paired=review.paired(reference, pairs),
            newly_decided=dict(responded),
            mean_edge_distance=time,
        )
    save(
        root / "probe_after.json",
        dict(
            posthoc=True,
            official=False,
            implementation=file_digest(__file__),
            source=digest(audit),
            results=report,
        ),
    )
    return report


if __name__ == "__main__":
    for key in trial.axes.task.prev.CODES:
        for label, result in build(key).items():
            print(
                key,
                label,
                result["summary"]["groups"],
                result["summary"]["positions"],
                result["newly_decided"],
                result["mean_edge_distance"],
            )
