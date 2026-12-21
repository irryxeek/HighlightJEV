"""Exact, duration-constrained decision making over alternative edits of each play."""

import math
from bisect import bisect_right
from dataclasses import dataclass

from .protocol import cuts, validate


@dataclass(frozen=True)
class Cut:
    event: str
    name: str
    start: int
    end: int
    value: float
    complete: float

    @property
    def seconds(self):
        return self.end - self.start


@dataclass(frozen=True)
class Plan:
    clips: tuple[Cut, ...] = ()

    @property
    def score(self):
        return math.fsum(c.value for c in self.clips)

    @property
    def seconds(self):
        return sum(c.seconds for c in self.clips)

    @property
    def objective(self):
        return (self.score, -self.seconds, math.fsum(c.complete for c in self.clips))

    @property
    def versions(self):
        return [(c.event, c.name) for c in self.clips]


def optimize(options, budget):
    """Weighted interval scheduling with a duration dimension.

    Every cut for one event contains the same two seconds. The interval
    constraint therefore also enforces mutual exclusion within an event.
    """
    if type(budget) is not int or budget < 0:
        raise ValueError("Budget must be a nonnegative integer in seconds")
    order = sorted(options, key=lambda c: (c.end, c.start, c.event, c.name))
    limits = {}
    for c in order:
        if c.start < 0 or type(c.seconds) is not int or c.seconds <= 0 or not math.isfinite(c.value):
            raise ValueError("Invalid edit interval or value")
        a, b = limits.get(c.event, (c.start, c.end))
        limits[c.event] = max(a, c.start), min(b, c.end)
        if limits[c.event][0] >= limits[c.event][1]:
            raise ValueError("Versions of an event must share a core")
    capacity = min(budget, sum(c.seconds for c in order))
    table = [[Plan()] * (capacity + 1)]
    ends = [c.end for c in order]
    for i, c in enumerate(order):
        compatible = bisect_right(ends, c.start, hi=i)
        row = table[-1].copy()
        for b in range(c.seconds, capacity + 1):
            trial = Plan(table[compatible][b - c.seconds].clips + (c,))
            if trial.objective > row[b].objective:
                row[b] = trial
        table.append(row)
    return table[-1][-1]


def explain(record, duration, threshold=0.5):
    if not 0 < threshold <= 1:
        raise ValueError("Completeness threshold outside (0, 1]")
    variants = cuts(record["meta"]["t"], duration)
    answers = record["answers"]
    validate(answers, variants)
    p = answers["value"]["probabilities"]
    retain = p["useful"] + p["standout"]
    value = retain + p["standout"]
    options = {}
    for name, (a, b) in variants.items():
        q = answers[name]["probabilities"]
        options[name] = {
            "start": a,
            "end": b,
            "complete": q["complete"],
            "unknown": q["unknown"],
            "mode": max(q, key=q.get),
            "eligible": retain > 0.5 and q["complete"] >= threshold,
        }
    return {
        "event": record["meta"]["event"],
        "t": record["meta"]["t"],
        "value": value,
        "retain": retain,
        "value_mode": max(p, key=p.get),
        "unknown": p["unknown"],
        "cuts": options,
    }


def choices(events):
    return [
        Cut(e["event"], k, c["start"], c["end"], e["value"], c["complete"])
        for e in events
        for k, c in e["cuts"].items()
        if c["eligible"]
    ]


def review_order(events, budget, already=()):
    """One-step sensitivity screen, not a prediction of gains or an oracle.

    Consider losing an accepted event or cut, or making a specific missing
    alternative eligible. Review only uncertain, schedule-changing events.
    """
    available = choices(events)
    now = optimize(available, budget)
    candidates = []
    for event in events:
        eid = event["event"]
        if eid in already:
            continue
        present = dict(now.versions).get(eid)
        others = [c for c in available if c.event != eid]
        best = None

        def consider(hypothesis, changed, probability, unknown, eid=eid):
            nonlocal best
            if not (0.2 <= probability <= 0.8 or unknown >= 0.2):
                return
            trial = optimize(changed, budget)
            if now.versions == trial.versions:
                return
            # One second saved breaks utility ties. It never changes the edit objective.
            sensitivity = abs(now.score - trial.score) + abs(now.seconds - trial.seconds) / max(budget, 1)
            uncertainty = max(4 * probability * (1 - probability), unknown)
            candidate = {
                "event": eid,
                "hypothesis": hypothesis,
                "uncertainty": uncertainty,
                "sensitivity": sensitivity,
                "priority": sensitivity * uncertainty,
                "before": now.versions,
                "if_flipped": trial.versions,
            }
            if candidate["priority"] > 0 and (best is None or candidate["priority"] > best["priority"]):
                best = candidate

        if present:
            consider("event_rejected", others, event["retain"], event["unknown"])
            c = event["cuts"][present]
            consider(
                f"{present}_fails",
                [v for v in available if (v.event, v.name) != (eid, present)],
                c["complete"],
                c["unknown"],
            )
        for key, c in event["cuts"].items():
            if c["eligible"] or c["end"] - c["start"] > budget:
                continue
            if event["retain"] < 0.2 and event["unknown"] < 0.2:
                continue
            if c["complete"] < 0.2 and c["unknown"] < 0.2:
                continue
            value = event["value"] if event["retain"] > 0.5 else event["value"] + event["unknown"]
            new = Cut(eid, key, c["start"], c["end"], value, c["complete"])
            if event["retain"] <= 0.5:
                consider(f"eligible_{key}", available + [new], event["retain"], event["unknown"])
            else:
                consider(f"complete_{key}", available + [new], c["complete"], c["unknown"])
        if best:
            candidates.append(best)
    return sorted(candidates, key=lambda r: (-r["priority"], r["event"]))
