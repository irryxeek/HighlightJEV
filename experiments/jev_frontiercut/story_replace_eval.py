"""Review decisions and executed substitutions only after the two edit grids are locked."""

import argparse
from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_evidence, story_factors_eval
from . import story_replace as trial
from . import story_replace_decide as decide
from .local_p01_arms import check_time


def diff(old, new):
    gained = sorted(set(new["hits"]) - set(old["hits"]))
    lost = sorted(set(old["hits"]) - set(new["hits"]))
    result = new["whole"] - old["whole"]
    what = (
        "improved" if result > 0 else "worse" if result < 0 else "substitution" if gained or lost else "same"
    )
    return dict(
        delta=result, gained=gained, lost=lost, change=what, seconds=round(new["seconds"] - old["seconds"], 6)
    )


def support(proposals, grid, baseline, rows, marks):
    out = {}
    code = proposals["code"]
    for key, item in proposals["slots"].items():
        if not item["alternate"]:
            continue
        origin = item["base"]
        before = grid["plans"][origin]
        after = trial.replace(rows[item["arm"]], before, item["index"], item["alternate"])
        metrics = story_factors_eval.metrics(code, after, marks)
        out[key] = dict(
            summary=metrics,
            difference=diff(baseline[origin], metrics),
            original=trial.interval(rows[item["arm"]], item["original"]),
            alternate=trial.interval(rows[item["arm"]], item["alternate"]),
        )
    return out


def count_choices(items):
    return dict(
        decisions=dict(Counter(x["decision"] for x in items)),
        directions=dict(Counter(label for x in items for label in x["display"])),
        keep_first=sum(x["display"] == ["first", "first"] for x in items),
        keep_second=sum(x["display"] == ["second", "second"] for x in items),
    )


def review(code, grid):
    check_time()
    folder = trial.ROOT / code
    doc = trial.locked(code)
    raw = read(folder / "record.json")
    marks = story_evidence.examples(code)
    rows = trial.base.sources(code)[0]
    results = {k: story_factors_eval.metrics(code, p, marks) for k, p in grid["plans"].items()}
    available = support(doc, grid, results, rows, marks)
    effects = {k: diff(results[k.rsplit("_", 1)[0]], results[k]) for k in grid["changed"]}
    for tag, label in grid["changed"].items():
        if label and effects[tag] != available[label]["difference"]:
            raise ValueError("Executed change differs from assessed alternative")
    stats = {}
    for kind in decide.ask.QUESTIONS:
        items = {
            k: decision
            for base in doc["starts"]
            for k, decision in grid["decisions"][base + "_" + kind].items()
        }
        if items.keys() != available.keys():
            raise ValueError("Incomplete audit")
        decisions = {}
        unique = {}
        request_keys = set()
        for k, item in items.items():
            keys = tuple(r["key"] for r in raw["records"][k][kind])
            request_keys.update(keys)
            if keys in unique and unique[keys]["decision"] != item["decision"]:
                raise ValueError("Decision mismatch for identical request")
            unique[keys] = item
            decisions[k] = item["decision"]
        outcome = {
            tag: dict(Counter(available[k]["difference"]["change"] for k, v in decisions.items() if v == tag))
            for tag in ("original", "alternate", "disputed", "abstain")
        }
        cases = [d for t, d in effects.items() if t.endswith("_" + kind) and grid["changed"][t]]
        stats[kind] = dict(
            **count_choices(items.values()),
            unique=count_choices(unique.values()),
            calls=len(request_keys),
            forward_s=sum(raw["traces"][key]["cost"]["forward_s"] for key in sorted(request_keys)),
            alternate_if_taken=outcome,
            changed=dict(Counter(d["change"] for d in cases)),
        )
    return dict(
        official=False,
        scope="development",
        code=code,
        seal=digest(grid),
        marks=digest(marks),
        cost=raw["cost"],
        available=available,
        all_alternates=dict(Counter(v["difference"]["change"] for v in available.values())),
        results=results,
        effects=effects,
        stats=stats,
    )


def run(action):
    grids = {code: decide.select(code) for code in trial.prev.CODES}
    if action == "review":
        for code, grid in grids.items():
            report = review(code, grid)
            save(trial.ROOT / code / "impact.json", report)
            print(code, report["all_alternates"])
            for k, v in report["stats"].items():
                print(k, v)
            for k, v in report["effects"].items():
                if grid["changed"][k]:
                    print(k, v)
    elif action == "audit":
        for code, grid in grids.items():
            check_time()
            folder = trial.ROOT / code
            if read(folder / "impact.json") != review(code, grid):
                raise ValueError("Invalid development report")
            story_evidence.audit(folder, code)
            movies = read(folder / "movies.json")
            unique = {}
            for key, p in grid["plans"].items():
                if unique.setdefault(trial.base.physical(p), movies[key]["sha256"]) != movies[key]["sha256"]:
                    raise ValueError("Identical cut produced two files")
            if len(set(unique.values())) != len(unique):
                raise ValueError("Duplicate file for different physical edits")
            print(code, "verified", len(movies), "variants", len(unique), "unique")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("review", "audit"))
    run(cli.parse_args().action)
