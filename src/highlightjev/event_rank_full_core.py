"""Full-scope event construction, preserving the completed pilot's merge policy."""

import itertools
import json
from dataclasses import asdict

from .contracts import Interval, unique_winner
from .event_rank import apply_comparisons, candidate_plan, export_order
from .l2_pilot import CONFIG
from .pipeline import candidates
from .prompts import merge_question
from .qv_tail_repair import annotation_grid


def merge_plan(row, items):
    chosen = candidates(items, CONFIG)
    pairs = [
        (a, b)
        for a, b in zip(chosen, chosen[1:], strict=False)
        if abs(a.interval.end - b.interval.start) < 1e-8
        and b.interval.end - a.interval.start <= CONFIG.max_merge_seconds
    ]
    questions = []
    for a, b in pairs[: CONFIG.max_merge_questions]:
        q = merge_question(a.interval, b.interval)
        if row["dataset"] == "qv":
            q["query"] += (
                " User request: "
                + json.dumps(row["query"], ensure_ascii=False)
                + (
                    ". Evaluate the event relation in this request context; the request is not evidence that an event occurred."
                )
            )
        q["id"] = row["key"] + ":" + q["id"]
        questions.append({"a": a.interval.id, "b": b.interval.id, "question": q})
    return {
        "selected_ids": [x.interval.id for x in chosen],
        "intervals": [asdict(x.interval) for x in chosen],
        "questions": questions,
    }


def assemble_events(plan, answers):
    """Only build intervals; never call the obsolete event absolute scorer."""
    expected = {x["question"]["id"] for x in plan["questions"]}
    if set(answers) != expected:
        raise ValueError("Every merge decision must be accounted for exactly once")
    edges, decisions = set(), []
    for x in plan["questions"]:
        p = answers[x["question"]["id"]]
        if len(p) != 3:
            raise ValueError("Three-way merge choice required")
        yes = unique_winner(p) == 0
        decisions.append({"a": x["a"], "b": x["b"], "probabilities": list(p), "merge": yes})
        if yes:
            edges.add((x["a"], x["b"]))
    groups = []
    for t in plan["intervals"]:
        if (
            groups
            and (groups[-1][-1]["id"], t["id"]) in edges
            and t["end"] - groups[-1][0]["start"] <= CONFIG.max_merge_seconds
        ):
            groups[-1].append(t)
        else:
            groups.append([t])
    events = []
    for g in groups:
        ids = tuple(t["id"] for t in g)
        t = g[0] if len(g) == 1 else asdict(Interval("m:" + "+".join(ids), g[0]["start"], g[-1]["end"], ids))
        # JSON-normalize tuples; byte-identical interval meaning to completed L2.
        events.append({"interval": json.loads(json.dumps(t))})
    return {"events": events, "selected_ids": plan["selected_ids"], "merge_decisions": decisions}


def reachable_audit(plan, scores):
    """No GT/model: enumerate merge states, audit the unchanged numerical export."""
    lookup = {x["id"]: x for x in plan["intervals"]}
    low, high, max_calls, states = None, None, 0, 0
    for bits in itertools.product((False, True), repeat=len(plan["questions"])):
        ans = {
            q["question"]["id"]: ([1.0, 0.0, 0.0] if bit else [0.0, 1.0, 0.0])
            for q, bit in zip(plan["questions"], bits, strict=True)
        }
        events = assemble_events(plan, ans)["events"]
        anchors = []
        for e in events:
            ids = e["interval"]["parents"] or [e["interval"]["id"]]
            known = [(scores[i], lookup[i]["end"] - lookup[i]["start"]) for i in ids if scores[i] is not None]
            if known:
                mean = sum(v * dt for v, dt in known) / sum(dt for _, dt in known)
                anchors.append((mean, min(v for v, _ in known), max(v for v, _ in known)))
        if anchors:
            lo, hi = min(a for a, _, _ in anchors), max(a for a, _, _ in anchors)
            a = min(v - mean + lo for mean, v, _ in anchors)
            b = max(v - mean + hi for mean, _, v in anchors)
            low = a if low is None else min(low, a)
            high = b if high is None else max(high, b)
        max_calls = max(max_calls, len(anchors) * (len(anchors) - 1))
        states += 1
    return {
        "states": states,
        "max_comparison_calls": max_calls,
        "min_possible_known_export": low,
        "max_possible_known_export": high,
        "unknown_floor_safe": low is None or low > -1,
    }


def annotated_curve(prediction, row):
    dense = prediction["dense"]
    if row["duration"] != row["annotation_duration"]:
        dense = annotation_grid(dense, row["annotation_duration"], row["duration"])
    return [x["score"] for x in dense]


def identity_plan(row, l1, events, scores, original):
    plan = candidate_plan(row, l1, events, scores)
    pred = export_order(plan, plan["baseline_order"], l1, row["duration"], row["grid_seconds"])
    if annotated_curve(pred, row) != original:
        raise ValueError("Unchanged ordering must reproduce the old full curve exactly")
    return plan


def guarded_result(plan, responses, l1, row):
    result = apply_comparisons(plan, responses, l1, row["duration"], row["grid_seconds"])
    proposal = result["prediction"]
    unsafe = [
        w["interval"]["id"]
        for w in proposal["local"]
        if w["export_score"] is not None and w["export_score"] <= -1
    ]
    result["export_guard"] = {
        "triggered": bool(unsafe),
        "unsafe_known_windows": unsafe,
        "policy": "Retain entire baseline curve on actual known<=unknown export; keep proposed order and offsets for audit.",
    }
    if unsafe:
        result["proposed_prediction"] = proposal
        result["prediction"] = export_order(
            plan, plan["baseline_order"], l1, row["duration"], row["grid_seconds"]
        )
    return result
