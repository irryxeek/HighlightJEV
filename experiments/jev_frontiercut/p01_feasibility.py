"""Count possible durations and retained source intervals. Never export a label-derived edit."""

from collections import Counter
from itertools import product
from math import prod
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_budget as job


def assign(spans, events):
    groups = [[] for _ in spans]
    if (
        not spans
        or any(a >= b for a, b in spans)
        or any(p[1] > q[0] for p, q in zip(spans, spans[1:], strict=False))
    ):
        raise ValueError("Nonoverlapping clips required")
    for k, (s, action, t) in events.items():
        parents = [i for i, (a, b) in enumerate(spans) if a <= s < action < t <= b]
        if len(parents) != 1:
            raise ValueError("Prior hit does not have a single complete source interval")
        groups[parents[0]].append(k)
    return groups


def count(spans, events, limits, required):
    groups = assign(spans, events)
    grid = Counter({(0, 0): 1})
    for (a, b), ks, limit in zip(spans, groups, limits, strict=True):
        if limit not in (0, 1, 2) or b - a - 2 * limit * job.STEP < 3.5:
            raise ValueError("Illegal removal limit")
        options = Counter()
        for left, right in product(range(limit + 1), repeat=2):
            kept = sum(
                a + job.STEP * left <= events[k][0] and events[k][-1] <= b - job.STEP * right for k in ks
            )
            options[left + right, kept] += 1
        nxt = Counter()
        for (blocks, n), weight in grid.items():
            for (add, k), freq in options.items():
                nxt[blocks + add, n + k] += weight * freq
        grid = nxt
    if sum(grid.values()) != prod((x + 1) ** 2 for x in limits):
        raise ValueError("Lost combinations")
    distribution = {n: c for (blocks, n), c in sorted(grid.items()) if blocks == required}
    if not distribution:
        raise ValueError("Budget cannot be filled")
    maximum = max(blocks for blocks, n in grid if n == len(events))
    return dict(
        blocks=required,
        total=sum(distribution.values()),
        all_retained=distribution.get(len(events), 0),
        histogram=distribution,
        minimum_seconds=sum(b - a for a, b in spans) - job.STEP * maximum,
    )


def collisions(spans, events, plan):
    groups = assign(spans, events)
    edges = {
        (r["index"], r["edge"], r["depth"]): dict(rank=i + 1, safe=r["safe"])
        for i, r in enumerate(plan["ranking"][: plan["required"]])
    }
    out = []
    for i, ((a, b), ks, (left, right)) in enumerate(zip(spans, groups, plan["removed"], strict=True)):
        for k in ks:
            s, _, e = events[k]
            for side, available, removed in ((0, s - a, left), (1, b - e, right)):
                for depth in range(1, removed + 1):
                    lost = min(job.STEP, job.STEP * depth - available)
                    if lost > 0:
                        out.append(
                            dict(
                                event=k,
                                side=("head", "tail")[side],
                                depth=depth,
                                seconds=round(lost, 4),
                                **edges[i, side, depth],
                            )
                        )
    return out


def review():
    job.check_time()
    script = Path(__file__)
    orig = job.build()
    data = read(job.ROOT / "comparison.json")
    if data["official"] or data["source"] != digest(orig):
        raise ValueError("Unknown archive")
    out = {}
    for bank, d in data["methods"].items():
        arms = d["arms"]
        uncut = arms["uncut"]
        spans = uncut["edl"]
        events = {k: uncut["strict_events"][k]["source_window"] for k in uncut["results"]["strict"]["passed"]}
        out[bank] = {}
        for limit, method in enumerate(("one", "two"), start=1):
            plan = orig["details"][bank]["versions"][method]
            if job.trim(spans, plan["removed"]) != arms[method]["edl"]:
                raise ValueError("Mismatched physical edit")
            allowed = {r["index"] for r in plan["ranking"]}
            limits = [limit if i in allowed else 0 for i in range(len(spans))]
            if len(allowed) * limit * 2 != len(plan["ranking"]):
                raise ValueError("Unequal number of admissible choices")
            entry = count(spans, events, limits, plan["required"])
            entry["contacts"] = collisions(spans, events, plan)
            entry["lost_hits"] = d["contrasts"]["strict"][method]["comparisons"]["uncut"]["lost"]
            entry["kept_whole"] = len(events) - len({r["event"] for r in entry["contacts"]})
            if entry["kept_whole"] not in entry["histogram"]:
                raise ValueError("Inconsistent original-source coverage")
            print(
                bank,
                method,
                entry["total"],
                entry["all_retained"],
                entry["minimum_seconds"],
                entry["kept_whole"],
                entry["lost_hits"],
                [
                    (r["event"], r["side"], r["depth"], r["seconds"], r["rank"], round(r["safe"], 3))
                    for r in entry["contacts"]
                ],
            )
            entry["histogram"] = {str(k): v for k, v in entry["histogram"].items()}
            out[bank][method] = entry
    save(
        job.ROOT / "feasibility_checked.json",
        dict(
            methods=out,
            prior=digest(data),
            official=False,
            protocol=file_digest(script.with_name("p01_feasibility_1221.md")),
            implementation=file_digest(script),
        ),
    )


if __name__ == "__main__":
    review()
