"""After both grids are sealed, audit alternative opportunities and actual edits separately."""

import argparse
from collections import Counter
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_axes as axis
from . import story_axes_decide as make
from . import story_evidence, story_factors_eval
from . import story_replace as task
from . import story_replace_eval as prior
from . import story_replace_order as order
from .local_p01_arms import check_time


def effects_for(slots, labels):
    if not slots.keys() <= labels.keys():
        raise ValueError("Missing slot assessment")
    return {
        decision: dict(
            Counter(labels[k]["difference"]["change"] for k, d in slots.items() if d["decision"] == decision)
        )
        for decision in ("original", "alternate", "disputed", "abstain")
    }


def per_method(grid, kind, available, subset=None):
    items = {
        key: d
        for tag, local in grid["decisions"].items()
        if tag.endswith("_" + kind)
        for key, d in local.items()
    }
    if set(items) != set(available):
        raise ValueError("Missing position")
    if subset is not None:
        items = {k: items[k] for k in subset}
    differences = [order.separate(grid["votes"][key][kind]) for key in items]
    return dict(
        **prior.count_choices(items.values()),
        order=order.summarize(differences) if differences else None,
        possible=effects_for(items, available),
        executed=[v for k, v in grid["changed"].items() if k.endswith("_" + kind) and v in items],
    )


def compare(grid, old_method, new_method, available):
    def flatten(kind):
        return {
            k: v["decision"]
            for label, local in grid["decisions"].items()
            if label.endswith("_" + kind)
            for k, v in local.items()
        }

    a, b = flatten(old_method), flatten(new_method)
    if a.keys() != b.keys() or a.keys() != available.keys():
        raise ValueError("Incomplete comparison")
    return {k: dict(before=a[k], after=b[k], impact=available[k]["difference"]) for k in a if a[k] != b[k]}


def review(code, grid):
    check_time()
    doc, raw, old = make.proposals(code)
    prev = read(task.ROOT / code / "impact.json")
    marks = story_evidence.examples(code)
    if prev["seal"] != digest(read(task.ROOT / code / "plans.json")) or prev["marks"] != digest(marks):
        raise ValueError("Earlier assessment or predeclared review spans changed")
    rows = task.base.sources(code)[0]
    results = {k: story_factors_eval.metrics(code, p, marks) for k, p in grid["plans"].items()}
    available = prior.support(doc, grid, results, rows, marks)
    if available != prev["available"] or any(results[k] != v for k, v in prev["results"].items()):
        raise ValueError("Historical audit mismatch")
    effects = {}
    for tag, key in grid["changed"].items():
        base = tag.rsplit("_", 1)[0]
        effects[tag] = prior.diff(results[base], results[tag])
        if key is not None and (
            doc["slots"][key]["base"] != base or effects[tag] != available[key]["difference"]
        ):
            raise ValueError("Substitution predicted and executed differently")
        if key is None and grid["plans"][tag] != grid["plans"][base]:
            raise ValueError("Edited despite no chosen option")
    disputed = sorted(
        k
        for tag, local in grid["decisions"].items()
        if tag.endswith("_edit")
        for k, row in local.items()
        if row["decision"] == "disputed"
    )
    cost = {}
    for kind in make.ask.QUESTIONS:
        keys = sorted({r["key"] for v in old["records"].values() for r in v[kind]})
        cost[kind] = trace_summary([old["traces"][k] for k in keys])
    cost.update(raw["costs"])
    cost["control"] = old["cost"]
    cost["split"] = trace_summary([tr for kind in axis.STEMS for tr in raw["traces"][kind].values()])
    if any(
        cost["control"][key] != cost["split"][key]
        or cost["joint"][key] * (1 if key == "questions" else 2) != cost["split"][key]
        for key in ("calls", "questions", "visual_tokens")
    ):
        raise ValueError("Unmatched computational budgets")
    return dict(
        official=False,
        development=True,
        seal=digest(grid),
        old_impact=digest(prev),
        code=code,
        available=available,
        results=results,
        effects=effects,
        cost=cost,
        disputed=disputed,
        all_positions={k: per_method(grid, k, available) for k in make.METHODS},
        disputed_positions={k: per_method(grid, k, available, disputed) for k in make.METHODS},
        transitions={
            a + "_" + b: compare(grid, a, b, available)
            for a, b in [("edit", "split"), ("control", "split"), ("split", "joint"), ("focus", "link")]
        },
    )


def audit(code, grid):
    folder, plans = make.delivery(code, grid)
    movies = read(folder / "movies.json")
    story_evidence.audit(folder, code)
    evidence = read(folder / "evidence.json")
    unique = {}
    for key, p in plans.items():
        receipt = movies[key]
        if unique.setdefault(task.base.physical(p), receipt)["sha256"] != receipt["sha256"]:
            raise ValueError("Duplicate rendering drift")
    hashes = {v["sha256"] for v in unique.values()}
    if len(hashes) != len(unique) or digest(plans) != evidence["plan"]:
        raise ValueError("Media collisions or manifest drift")
    stats = [evidence["results"][rec["owner"]]["physical"] for rec in unique.values()]
    patches = [p for report in stats for p in report["patches"]]
    valid = [p for p in patches if p["ncc"] is not None]
    summary = dict(
        code=code,
        official=False,
        variants=len(plans),
        unique=len(unique),
        new=sum(folder in Path(v["path"]).parents for v in unique.values()),
        files=sorted(hashes),
        manifest=digest(movies),
        audit=digest(evidence),
        total_patches=len(patches),
        valid_patches=len(valid),
        min_ncc=min(p["ncc"] for p in valid),
        max_lag_ms=max(abs(p["lag_ms"]) for p in valid),
        word_intersections=sum(len(row["word_intersections"]) for row in stats),
    )
    save(folder / "summary.json", summary)
    print(code, {k: v for k, v in summary.items() if k not in ("files", "manifest", "audit")})


def run(mode):
    grids = {code: make.select(code) for code in task.prev.CODES}
    for code, grid in grids.items():
        result = review(code, grid)
        save(axis.ROOT / code / "impact.json", result)
        print(code, "old disputed", len(result["disputed"]))
        for k, v in result["all_positions"].items():
            print(k, v["decisions"], v["possible"]["alternate"], v["executed"])
        if mode == "audit":
            audit(code, grid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("review", "audit"))
    run(parser.parse_args().mode)
