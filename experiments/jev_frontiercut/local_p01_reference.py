"""Check a source-only basketball log against observed score transitions before local scoring."""

import argparse
import csv
import hashlib
import math
from collections import Counter
from pathlib import Path

from .offline_p01 import DEFAULT_TASK, TASK, write_json


def reconcile(snapshots, rows):
    """Require every change in the two scores to have an explanation, including free throws."""
    if len(snapshots) < 2 or any(len(x) != 3 or min(x) < 0 for x in snapshots):
        raise ValueError("Invalid scoreboard observations")
    totals = {}
    for k, (before, after) in enumerate(zip(snapshots[:-1], snapshots[1:], strict=True), 1):
        if before[0] >= after[0] or any(a > b for a, b in zip(before[1:], after[1:], strict=True)):
            raise ValueError("Out-of-order scoreboard")
        for j, team in enumerate(("LA", "NY"), 1):
            totals[k, team] = after[j] - before[j]
    events = []
    points = Counter()
    for r in rows:
        k, side, kind, pts = int(r["key"]), r["side"], r["kind"], int(r["points"])
        if (k, side) not in totals or kind not in ("in", "border", "FT", "out"):
            raise ValueError(f"Unresolved occurrence {k}")
        if pts not in (1, 2) or (kind != "FT" and pts != 2):
            raise ValueError("Unexpected points in this two-point era game")
        totals[k, side] -= pts
        points[kind] += pts
        if kind != "FT" or r.get("action_s"):
            time = float(r["action_s"])
            if not snapshots[k - 1][0] <= time <= snapshots[k][0]:
                raise ValueError(f"Action {time} outside the score observations for {k}")
        if kind not in ("in", "border"):
            continue
        a, b, c = [float(r[f"{stage}_s"]) for stage in ("start", "action", "end")]
        if not all(math.isfinite(t) for t in (a, b, c)) or not 0 <= a < b < c:
            raise ValueError("Invalid event boundaries")
        events.append(dict(start_s=a, action_s=b, end_s=c, kind=kind, side=side))
    residual = {str(k): n for k, n in totals.items() if n}
    if residual:
        raise ValueError(f"Score changes not reconciled: {residual}")
    events.sort(key=lambda e: e["start_s"])
    if not events or any(a["end_s"] >= b["start_s"] for a, b in zip(events[:-1], events[1:], strict=True)):
        raise ValueError("Expected disjoint source events")
    return [{**e, "id": f"E{i:02d}"} for i, e in enumerate(events, 1)], dict(points)


def variants(events):
    clear = [e for e in events if e["kind"] == "in"]
    if not clear:
        raise ValueError("No confirmed events")
    yield "strict", clear
    yield "inclusive", events
    # Change endpoints only. Do not optimize parameters against the resulting scores.
    for name, pad in (("wider", 0.5), ("narrower", -0.5)):
        adjusted = []
        for e in clear:
            a, b, c = max(0, e["start_s"] - pad), e["action_s"], e["end_s"] + pad
            if not a < b < c or (adjusted and a <= adjusted[-1]["end_s"]):
                raise ValueError(f"Invalid boundary sensitivity variant {name}")
            adjusted.append({**e, "start_s": a, "end_s": c})
        yield name, adjusted


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def freeze(folder, source):
    snapshots = folder / "snapshots.txt"
    ledger = folder / "ledger.csv"
    items = [list(map(int, line.split())) for line in snapshots.read_text().splitlines()]
    with ledger.open(newline="") as f:
        events, points = reconcile(items, list(csv.DictReader(f)))
    stamp = dict(
        task_id=TASK,
        input_sha256=sha(source),
        ledger_sha256=sha(ledger),
        snapshots_sha256=sha(snapshots),
        counts=points,
        first=items[0],
        last=items[-1],
        n_scoreboards=len(items),
        official=False,
        origin="AI-assisted review of original scoreboard, frames and speech. Development only.",
    )
    manifest = {}
    outputs = dict(variants(events))
    for name, segment_list in outputs.items():
        path = folder / f"{name}.json"
        write_json(path, {**stamp, "variant": name, "events": segment_list})
        manifest[name] = dict(n=len(segment_list), sha256=sha(path))
    write_json(folder / "freeze.json", {**stamp, "variants": manifest})
    return stamp, manifest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--source", type=Path, default=DEFAULT_TASK / "environment/Input/source.mp4")
    args = p.parse_args()
    print(freeze(args.folder, args.source))
