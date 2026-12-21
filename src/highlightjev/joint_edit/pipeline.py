"""From immutable two-second proposals to a chronological edit decision list (EDL)."""

import time
from dataclasses import asdict
from pathlib import Path

from ..campaign import atomic, read
from ..contracts import digest
from .media import render
from .planner import choices, explain, optimize, review_order
from .protocol import cuts


def describe(plan):
    return {"seconds": plan.seconds, "utility": plan.score, "clips": [asdict(c) for c in plan.clips]}


def edit(game, engine, root, budget=30, reviews=2, threshold=0.5):
    if type(reviews) is not int or reviews < 0 or type(budget) is not int or budget < 0:
        raise ValueError("Invalid budget or review count")
    if not 0 < threshold <= 1:
        raise ValueError("Invalid completeness threshold")
    ids = [e["id"] for e in game["events"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate event ids")
    events = {e["id"]: e for e in game["events"]}
    omitted = []
    current, trace, history = {}, [], []
    for event in events.values():
        versions = cuts(event["core_start"], game["duration"])
        if not any(b - a <= budget for a, b in versions.values()):
            omitted.append(event["id"])
            continue
        row = engine.decide(game, event, root, 1)
        trace.append(row)
        current[event["id"]] = explain(row, game["duration"], threshold)
    plan = optimize(choices(current.values()), budget)
    initial = describe(plan)
    reviewed = set()
    while len(reviewed) < reviews:
        candidates = review_order(list(current.values()), budget, reviewed)
        if not candidates:
            break
        winner = candidates[0]
        eid = winner["event"]
        row = engine.decide(game, events[eid], root, 3)
        trace.append(row)
        before = current[eid]
        current[eid] = explain(row, game["duration"], threshold)
        reviewed.add(eid)
        plan = optimize(choices(current.values()), budget)
        history.append(
            {"trigger": winner, "earlier": before, "updated": current[eid], "new_plan": describe(plan)}
        )
    selected = dict(plan.versions)
    for e in current.values():
        if e["event"] in selected:
            e["action"] = "accept"
            e["chosen"] = selected[e["event"]]
        elif e["retain"] <= 0.5:
            e["action"] = "abstain_value" if e["value_mode"] == "unknown" else "drop_value"
        elif not any(c["eligible"] for c in e["cuts"].values()):
            e["action"] = (
                "abstain_cut" if any(c["mode"] == "unknown" for c in e["cuts"].values()) else "drop_cut"
            )
        else:
            e["action"] = "skip_budget_or_overlap"
    return {
        "vid": game["vid"],
        "source": game["media_sha256"],
        "scout": game.get("scout", "montage32_frozen"),
        "budget_s": budget,
        "review_limit": reviews,
        "threshold": threshold,
        "omitted": omitted,
        "initial": initial,
        "reviews": history,
        "final": describe(plan),
        "events": list(current.values()),
        "status": "selected" if plan.clips else "abstain",
        "cost": {
            "forwards": len(trace),
            "questions": sum(len(r["answers"]) for r in trace),
            "frames": sum(len(r["frames"]) for r in trace),
            "forward_s": sum(r["cost"]["forward_s"] for r in trace),
        },
        "evidence": [
            {"event": r["meta"]["event"], "fps": r["meta"]["fps"], "signature": r["signature"]} for r in trace
        ],
    }


def export(game, edl, root, *, video=True):
    dest = Path(root) / "edits" / game["vid"] / digest(edl)[:16]
    dest.mkdir(exist_ok=True, parents=True)
    path = dest / "edl.json"
    if path.exists() and digest(read(path)) != digest(edl):
        raise ValueError("An archived decision list differs")
    if not path.exists():
        atomic(path, edl)
    if video and edl["status"] == "selected":
        spans = [(c["start"], c["end"]) for c in edl["final"]["clips"]]
        if (
            sum(b - a for a, b in spans) != edl["final"]["seconds"]
            or edl["final"]["seconds"] > edl["budget_s"]
        ):
            raise ValueError("Over-budget EDL")
        started = time.perf_counter()
        details = render(game["video_path"], spans, dest / "montage.mp4", height=720)
        if not (dest / "probe.json").exists():
            atomic(dest / "probe.json", {"media": details, "render_s": time.perf_counter() - started})
    return path
