"""Equal-cost replay. No ground truth or outcomes from unselected reviews in scheduling."""

from itertools import combinations
from statistics import mean

from highlightjev.campaign import read
from highlightjev.contracts import digest
from highlightjev.joint_edit.e1 import games
from highlightjev.joint_edit.inference import LocalValen
from highlightjev.joint_edit.planner import explain, review_order

from .base import FOLDER, MANIFEST, RUN, cached
from .replay import plan, save, versions


def trial(initial, dense, pick):
    events = [dense[e["event"]] if e["event"] in pick else e for e in initial]
    return dict(pick=list(pick), plan=plan(events))


def uncertainty(event):
    ps = [event["retain"]] + [c["complete"] for c in event["cuts"].values()]
    return min(abs(0.5 - p) for p in ps)


def schedules(initial, dense, cap=2):
    selectable = [e for e in initial if len(e["cuts"]) == 4]
    order = [e["event"] for e in selectable]
    if set(order) != set(dense) or len(set(order)) != len(order):
        raise ValueError("Missing or duplicate review")
    active = {e["event"]: e for e in initial}
    trace = []
    picked = []
    for _ in range(cap):
        candidates = review_order(list(active.values()), 30, picked)
        first = next((row for row in candidates if row["event"] in order), None)
        if first is None:
            break
        k = first["event"]
        picked.append(k)
        active[k] = dense[k]
        trace.append(first)
    m = len(picked)
    controls = {
        "none": [],
        "fixed": order[:m],
        "hash": sorted(order, key=lambda k: digest(["sv-review-1216", k]))[:m],
        "uncertain": [e["event"] for e in sorted(selectable, key=uncertainty)][:m],
        "adaptive": picked,
    }
    arms = {k: trial(initial, dense, v) for k, v in controls.items()}
    # The comparison arms are already frozen before enumerating the simple random expectation.
    population = [trial(initial, dense, ids) for ids in combinations(order, m)]
    return dict(arms=arms, trace=trace, uniform=population)


def frozen_inputs():
    inputs = read(RUN / "eval_arms.json")
    if digest(inputs) != read(FOLDER / "eval_stats.json")["sha256"]:
        raise ValueError("Inconsistent first pass")
    return inputs


def main():
    source = frozen_inputs()
    groups = {}
    timings = {}
    for g in games(MANIFEST):
        initial = source[g["vid"]]["original"]["events"]
        assert [e["id"] for e in g["events"]] == [e["event"] for e in initial] and [
            e["rank"] for e in g["events"]
        ] == list(range(1, 7))
        dense = {}
        for e, r in zip(g["events"], initial, strict=True):
            if len(r["cuts"]) != 4:
                continue
            path = RUN / cached(g, e, 3)
            if not path.is_file():
                raise FileNotFoundError(path)
            item = LocalValen("cuda").decide(g, e, RUN, 3)
            assert len(item["frames"]) == 42 and item["meta"]["fps"] == 3
            timings[e["id"]] = item["cost"]
            dense[e["id"]] = explain(item, g["duration"])
        info = schedules(initial, dense)
        assert info["arms"]["none"]["plan"] == source[g["vid"]]["original"]["plan"]
        groups[g["vid"]] = dict(info, dense=dense)
    assert len(timings) == 142
    save(RUN / "review_plans.json", groups)
    stats = {}
    for name in next(iter(groups.values()))["arms"]:
        rows = [s["arms"][name] for s in groups.values()]
        picks = [eid for e in rows for eid in e["pick"]]
        stats[name] = dict(
            reviews=len(picks),
            frames=42 * len(picks),
            forward_s=sum(timings[k]["forward_s"] for k in picks),
            decode_s=sum(timings[k]["decode_s"] for k in picks),
            changes=sum(
                versions(s["arms"][name]["plan"]) != versions(s["arms"]["none"]["plan"])
                for s in groups.values()
            ),
            nonempty=sum(p["plan"]["seconds"] > 0 for p in rows),
            seconds=sum(p["plan"]["seconds"] for p in rows),
        )
    expected = sum(
        mean(versions(trial["plan"]) != versions(s["arms"]["none"]["plan"]) for trial in s["uniform"])
        for s in groups.values()
    )
    result = dict(
        sha256=digest(groups),
        all_reviews=len(timings),
        all_frames=len(timings) * 42,
        all_forward_s=sum(i["forward_s"] for i in timings.values()),
        all_decode_s=sum(i["decode_s"] for i in timings.values()),
        statistics=stats,
        expected_changed_games=expected,
        allocation=[len(s["trace"]) for s in groups.values()],
    )
    save(FOLDER / "review_stats.json", result)
    print(result)


if __name__ == "__main__":
    main()
