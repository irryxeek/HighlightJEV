"""Diagnose time shifts against frozen references. No candidate selection or rendering."""

from collections import Counter, defaultdict
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_shift as shift
from .local_p01_arms import BASE, check_time


def boundaries(span):
    a, b = span
    if b - a <= 6:
        raise ValueError("No center block")
    return (a, a + 1.5, a + 3, b - 3, b - 1.5, b)


def block(span, t, endpoint=False):
    cuts = boundaries(span)
    for name, x, y in zip(shift.BLOCKS, cuts[:-1], cuts[1:], strict=True):
        if (x < t <= y) if endpoint else (x <= t < y):
            return name
    return None


def evidence(span, events):
    a, b = span
    visible = [v for v in events if a <= v["action_s"] < b]
    if len(visible) != 1:
        return None
    event = visible[0]
    origin = block(span, event["start_s"])
    result = block(span, event["end_s"], endpoint=True)
    activity = block(span, event["action_s"])
    sides = {}
    for side, edge, x, y in (("head", "A", a, a + 1.5), ("tail", "E", b - 1.5, b)):
        if activity == edge:
            sides[side] = "critical"
        elif origin and result and not any(e["start_s"] < y and x < e["end_s"] for e in events):
            sides[side] = "clear"
    return dict(
        event=event["id"], target=event["action_s"], action=activity, first=origin, last=result, sides=sides
    )


def summarize(rows):
    return dict(n=len(rows), **{arm: dict(Counter(x[arm] for x in rows)) for arm in shift.ARMS})


def paired(rows):
    # Within parent & side first, then equal weight to every event.
    groups = defaultdict(lambda: defaultdict(list))
    for x in rows:
        groups[(x["event"], x["parent"], x["side"])][x["status"]].append(x)
    events = defaultdict(list)
    for (event, parent, side), items in groups.items():
        if not items["critical"] or not items["clear"]:
            continue
        stats = {}
        for arm in shift.ARMS:
            stats[arm] = {k: mean(r[arm] == "trim" for r in group) for k, group in items.items()}
        events[event].append(dict(parent=parent, side=side, stats=stats))
    out = {}
    for arm in shift.ARMS:
        table = {
            name: {tag: mean(row["stats"][arm][tag] for row in group) for tag in ("critical", "clear")}
            for name, group in events.items()
        }
        out[arm] = {
            tag: mean(r[tag] for r in table.values()) if table else None for tag in ("critical", "clear")
        }
    missed = [list(k) for k, v in groups.items() if v["critical"] and not v["clear"]]
    return dict(
        n_events=len(events),
        n_pairs=sum(map(len, events.values())),
        means=out,
        details=dict(events),
        critical_without_control=missed,
    )


def diagnosis():
    check_time()
    all_rows = shift.load()
    src = read(shift.ROOT / "plans.json")
    if src["source"] != digest(all_rows) or src["protocol"] != file_digest(shift.PROTOCOL):
        raise ValueError("Changed plans")
    ref = BASE / "reference/strict.json"
    sha = file_digest(ref)
    if sha != read(BASE / "p01_summary.json")["reference_sha256"]["strict"]:
        raise ValueError("Reference changed")
    events = read(ref)["events"]
    observations = []
    edges = []
    full = []
    for parent in all_rows["trim"]:
        for i, dt in enumerate(shift.SHIFTS):
            trials = {arm: rows[parent][i] for arm, rows in all_rows.items()}
            span = trials["trim"]["span"]
            truth = evidence(span, events)
            if not truth:
                continue
            dd = min(abs(t - truth["target"]) for t in trials["trim"]["pts"])
            locator = trials["locate"]["blocks"]
            position = dict(**truth, parent=parent, shift=dt, span=span, distance=dd, locator=locator)
            observations.append(position)
            if truth["first"] and truth["last"]:
                full.append(position)
            for j, side in enumerate(("head", "tail")):
                if side in truth["sides"]:
                    edges.append(
                        dict(
                            event=truth["event"],
                            parent=parent,
                            side=side,
                            shift=dt,
                            span=span,
                            status=truth["sides"][side],
                            distance=dd,
                            **{arm: data["instruction"][j] for arm, data in trials.items()},
                        )
                    )
    stats = {t: summarize([v for v in edges if v["status"] == t]) for t in ("critical", "clear")}
    for side in ("head", "tail"):
        stats[side] = summarize([r for r in edges if r["status"] == "critical" and r["side"] == side])
    crit = [r for r in edges if r["status"] == "critical"]
    match = paired(edges)
    locations = dict(
        n=len(full),
        start=sum(v["first"] == v["locator"][0] for v in full),
        end=sum(v["last"] == v["locator"][1] for v in full),
        both=sum([v["first"], v["last"]] == v["locator"] for v in full),
        start_freq=dict(Counter(v["first"] for v in full)),
        end_freq=dict(Counter(v["last"] for v in full)),
        predicted=dict(Counter("".join(v["locator"]) for v in full)),
    )
    coverage = dict(
        eligible=len(observations),
        ids=sorted({v["event"] for v in observations}),
        n_critical_events=len({v["event"] for v in crit}),
        max_gap=max((x["distance"] for x in crit), default=None),
    )
    save(
        shift.ROOT / "timing.json",
        dict(
            official=False,
            scope="shifted diagnostic only",
            reference=sha,
            trial=digest(src),
            summary=stats,
            matched=match,
            positions=locations,
            coverage=coverage,
            observations=observations,
            edges=edges,
        ),
    )
    print(stats, coverage)
    print("pairs", match["n_pairs"], "events", match["n_events"], match["means"])
    print(locations)


if __name__ == "__main__":
    diagnosis()
