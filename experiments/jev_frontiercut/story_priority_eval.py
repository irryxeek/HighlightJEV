"""Separate the model's direct choices from its ties and the rules that kept existing edits."""

import argparse
from collections import Counter
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_evidence, story_factors_eval
from . import story_priority as job
from . import story_priority_decide as decide
from . import story_replace_eval as prev


def compare_gain(ballots, available):
    result = []
    for row in ballots:
        x, y = row["keys"]
        a, b = (available[k]["difference"]["delta"] for k in (x, y))
        preferred = None if a == b else (x if a > b else y)
        status = (
            "equal"
            if preferred is None
            else "unresolved"
            if row["winner"] is None
            else "higher"
            if row["winner"] == preferred
            else "lower"
        )
        result.append(dict(**row, deltas=[a, b], outcome=status))
    return result


def summary(data):
    competing = [x for x in data.values() if len(x["options"]) > 1]
    active = [x for x in competing if x["reason"] == "winner"]
    changes = [x for x in active if x["chosen"] != x["previous"]]
    return dict(
        n=len(data),
        eligible=len(competing),
        direct=len(active),
        fallback=len(competing) - len(active),
        changed=len(changes),
        effects=dict(Counter(x["effect"]["change"] for x in changes)),
    )


def assess(code, grid):
    folder = job.ROOT / code
    history = read(job.previous.axis.ROOT / code / "impact.json")
    prior = read(job.previous.axis.ROOT / code / "plans.json")
    doc = job.previous.axis.unseal(folder / "record.json")
    if (
        history["official"]
        or history["seal"] != digest(prior)
        or grid["raw"] != digest(doc)
        or doc["proof"]["prior"] != digest(prior)
    ):
        raise ValueError("Changed prior decisions")
    marks = story_evidence.examples(code)
    available = history["available"]
    report = {}
    for kind in job.QUESTIONS:
        shots = compare_gain(grid["contests"][kind], available)
        entries = {}
        for tag, item in grid["runs"].items():
            if not tag.endswith("_" + kind):
                continue
            key = tag.rsplit("_", 1)[0]
            origin = key.rsplit("_", 1)[0]
            actual = story_factors_eval.metrics(code, grid["plans"][tag], marks)
            chosen = item["chosen"]
            expected = available[chosen]["summary"] if chosen else history["results"][origin]
            if actual != expected or item["previous"] != prior["changed"][key]:
                raise ValueError("Wrong authorized substitute")
            effect = prev.diff(history["results"][key], actual)
            entries[tag] = dict(**item, result=actual, effect=effect)
        report[kind] = dict(
            positions=entries,
            summary=summary(entries),
            pairs=shots,
            stable=sum(x["winner"] is not None for x in shots),
            outcomes=dict(Counter(x["outcome"] for x in shots)),
        )
    results = dict(
        code=code,
        official=False,
        development=True,
        seal=digest(grid),
        history=digest(history),
        methods=report,
        costs=doc["costs"],
    )
    save(folder / "impact.json", results)
    return results


def audit(code, grid):
    folder = job.ROOT / code / "delivery"
    changes = {tag: grid["plans"][tag] for tag, r in grid["runs"].items() if r["chosen"] != r["previous"]}
    manifest = read(folder / "plans.json")
    movies = read(folder / "movies.json")
    if manifest["grid"] != digest(grid) or manifest["plans"] != changes or movies.keys() != changes.keys():
        raise ValueError("Mismatched film list")
    unique = {}
    if changes:
        story_evidence.audit(folder, code)
        ev = read(folder / "evidence.json")
        for tag, v in movies.items():
            ref = ev["results"][tag]["physical"]
            if ref["sha256"] != v["sha256"]:
                raise ValueError("Wrong receipt")
            key = decide.task.base.physical(changes[tag])
            entry = dict(
                sha256=ref["sha256"],
                new=folder in Path(v["path"]).parents,
                patches=len(ref["patches"]),
                valid=sum(p["ncc"] is not None for p in ref["patches"]),
                word_intersections=len(ref["word_intersections"]),
            )
            if unique.setdefault(key, entry) != entry:
                raise ValueError("Inconsistent file reuse")
        if len({v["sha256"] for v in unique.values()}) != len(unique):
            raise ValueError("Unexpected movie collision")
    result = dict(
        code=code,
        variants=len(changes),
        unique=len(unique),
        **{k: sum(v[k] for v in unique.values()) for k in ["new", "patches", "valid", "word_intersections"]},
    )
    save(folder / "summary.json", dict(result=result, items=unique, manifest=digest(movies)))
    print(result)


def main(mode):
    data = {c: decide.select(c) for c in decide.task.prev.CODES}
    for code, grid in data.items():
        job.check_time()
        result = assess(code, grid)
        for k, v in result["methods"].items():
            print(code, k, v["stable"], v["outcomes"], v["summary"])
        if mode == "audit":
            audit(code, grid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("review", "audit"))
    main(parser.parse_args().mode)
