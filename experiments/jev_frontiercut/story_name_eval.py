"""Verify the answer-based edit under balanced names against the very same pair inventory."""

from collections import Counter
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_name_select as choose


def agreement(a, b, margin):
    if a == b:
        return "equal"
    if margin == 0:
        return "tied"
    return "right" if (a - b) * margin > 0 else "wrong"


def main():
    choose.experiment.ctx.check_resource()
    plans = choose.frozen()
    baseline = read(choose.prior.ROOT / "comparison.json")
    earlier = read(choose.prior.ROOT / "plans.json")
    if baseline["plans"] != plans["old"] or digest(earlier) != plans["old"] or baseline["official"]:
        raise ValueError("Wrong local study")
    keys = earlier["phases"]["330"]["used"]
    if set(keys) != set(plans["pairs"]):
        raise ValueError("Missing comparisons")
    outcomes = {}
    for k in keys:
        left, right = [v["counts"][2] for v in baseline["traces"][k]["witnesses"]]
        value = plans["pairs"][k]
        table = {name: agreement(left, right, score) for name, score in value["scores"].items()}
        if table["AB"] != baseline["traces"][k]["judgments"]["both"]:
            raise ValueError("Control drift")
        outcomes[k] = table
    summary = {}
    for name, record in plans["ranks"].items():
        key = record["choices"]
        video = baseline["checked"][key]
        if file_digest(Path(video["path"])) != video["sha256"]:
            raise ValueError("Selected movie changed")
        comparison = dict(Counter(row[name] for row in outcomes.values()))
        summary[name] = dict(
            comparisons=comparison,
            edit=key,
            counts=baseline["versions"]["330"][key]["counts"][1:],
            movie=video,
        )
    old = baseline["summaries"]["330"]["outcomes"]
    if old["both"] != summary["AB"]["comparisons"] or old["single"].get("equal", 0) != 88:
        raise ValueError("Different set")
    control = baseline["summary"]["single"]["330"]
    winner = summary["balanced"]
    tests = dict(
        pairs=winner["comparisons"].get("right", 0) > old["single"]["right"],
        points=winner["counts"][1] > control[1],
        details=winner["counts"][0] >= control[0],
    )
    changes = dict(Counter(v["AB"] + "_" + v["balanced"] for v in outcomes.values()))
    save(
        choose.ROOT / "comparison.json",
        dict(
            source=digest(plans),
            parent=digest(baseline),
            known=True,
            official=False,
            summary=summary,
            outcomes=outcomes,
            changes=changes,
            tests=tests,
            passed=all(tests.values()),
        ),
    )
    for k, v in summary.items():
        print(k, v["comparisons"], v["counts"], v["edit"])
    print(changes, tests)


if __name__ == "__main__":
    main()
