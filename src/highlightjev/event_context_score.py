"""Matched local rescoring with optional, explicitly serialized event preferences."""

import copy
import json

from .contracts import DIMENSIONS, Interval, ScoredInterval, dense_export, digest, grade
from .event_rank import pair_decision
from .qa_weighted_full import window_scores

VERSION = "EVENT_CONTEXT_SCORE_QV20_MR20_20261117_V1"
ARMS = ("A_event_only", "B_event_preferences")
BASELINE = "QA5_context_weighted"
RELATIVE = "QA_event_relative"
GUIDANCE = (
    " Additional event context follows. Event intervals and any prior preferences are context, "
    "not extra observations. Prior preferences concern whole-event highlight contribution across "
    "dimensions; they are fallible and do not assign a grade for this target or dimension. "
    "Judge the target interval and current dimension from the sampled visual context and original "
    "request using the unchanged level definitions. A preferred event may contain unimportant "
    "subintervals. Do not force score differences or a monotonic order. You may disagree with a "
    "prior preference. Unreported, disputed or unknown relations establish no order. "
    "Do not infer facts from a prior preference; select U when the visual evidence is insufficient. "
    "Event context: "
)


def event_context(plan, ranking):
    """No old anchors, pseudo-total order, labels, rationale, or model confidence enters prompts."""
    events = sorted(plan["candidates"], key=lambda e: e["interval"]["start"])
    aliases = {e["interval"]["id"]: f"E{i + 1}" for i, e in enumerate(events)}
    table = [
        {"id": aliases[e["interval"]["id"]], "start": e["interval"]["start"], "end": e["interval"]["end"]}
        for e in events
    ]
    decisions = ranking["decisions"]
    if len(decisions) != len(plan["pairs"]):
        raise ValueError("Missing frozen pair decisions")
    ignored = {tuple(x) for x in ranking["graph"]["ignored_cycle_edges"]}
    relations = []
    for pair, saved in zip(plan["pairs"], decisions, strict=True):
        recomputed = pair_decision(
            pair, {pair["ab"]: saved["probabilities_ab"], pair["ba"]: saved["probabilities_ba"]}
        )
        if recomputed != saved:
            raise ValueError("Frozen preference does not match AB/BA probabilities")
        relation = {"a": aliases[pair["a"]], "b": aliases[pair["b"]], "state": saved["state"]}
        if saved["edge"]:
            if tuple(saved["edge"]) in ignored:
                relation["state"] = "unresolved_cycle"
            else:
                relation["preferred"] = aliases[saved["edge"][0]]
        relations.append(relation)
    compared = {frozenset((r["a"], r["b"])) for r in relations}
    for i, a in enumerate(table):
        for b in table[i + 1 :]:
            if frozenset((a["id"], b["id"])) not in compared:
                relations.append({"a": a["id"], "b": b["id"], "state": "not_compared"})
    relations.sort(key=lambda r: (int(r["a"][1:]), int(r["b"][1:])))
    return table, relations, aliases


def make_plan(row, old_plan, ranking, l1, old_questions):
    table, relations, aliases = event_context(old_plan, ranking)
    by_window = {w["interval"]["id"]: w for w in l1}
    old_lookup = {(q["interval"]["id"], q["dimension"]): q for q in old_questions}
    members = {}
    for e in old_plan["candidates"]:
        t = e["interval"]
        for wid in e["parent_ids"]:
            if wid in members or wid not in by_window:
                raise ValueError("Overlapping or absent candidate parent")
            w = by_window[wid]["interval"]
            if not (t["start"] <= w["start"] < w["end"] <= t["end"]):
                raise ValueError("Target escapes its fixed event")
            members[wid] = aliases[t["id"]]
    targets = sorted(members, key=lambda w: by_window[w]["interval"]["start"])
    entries = {a: [] for a in ARMS}
    for arm in ARMS:
        for wid in targets:
            context = {
                "events": table,
                "target_event": members[wid],
                "prior_comparisons": relations if arm == ARMS[1] else [],
            }
            for d in DIMENSIONS:
                old = old_lookup[wid, d]
                if old["interval"] != by_window[wid]["interval"] or len(old["question"]["options"]) != 7:
                    raise ValueError("Frozen original scoring question changed")
                q = copy.deepcopy(old["question"])
                q["id"] = f"{VERSION}:{row['key']}:{arm}:{wid}:{d}"
                q["query"] += GUIDANCE + json.dumps(context, separators=(",", ":"), ensure_ascii=False)
                entries[arm].append(
                    {
                        "window": wid,
                        "dimension": d,
                        "event": members[wid],
                        "question": q,
                        "old_question_sha256": digest(old["question"]),
                    }
                )
    return {
        "events": table,
        "relations": relations,
        "targets": targets,
        "members": members,
        "entries": entries,
        "formal_questions": len(targets) * 10,
        "old_total_order_used": False,
        "old_scores_in_prompt": False,
        "unknown_candidate_included": True,
    }


def export_arm(plan, arm, responses, l1, weights, duration, grid_seconds):
    entries = plan["entries"][arm]
    if set(responses) != {e["question"]["id"] for e in entries}:
        raise ValueError("Exactly one response for every frozen new scoring question is required")
    lookup = {(e["window"], e["dimension"]): responses[e["question"]["id"]] for e in entries}
    fresh, local, items = [], [], []
    for old in l1:
        wid = old["interval"]["id"]
        if wid in plan["members"]:
            t = old["interval"]
            window = ScoredInterval(
                Interval(t["id"], t["start"], t["end"], tuple(t["parents"])),
                {d: grade(lookup[wid, d]) for d in DIMENSIONS},
            ).as_dict()
            window["interval"] = copy.deepcopy(t)
            fresh.append(window)
        else:
            window = old
        score = window_scores(window, weights)[BASELINE]
        t = old["interval"]
        interval = Interval(t["id"], t["start"], t["end"], tuple(t["parents"]))
        items.append(ScoredInterval(interval, {"weighted": {"score": score}}))
        known = [d for d in DIMENSIONS if window["dimensions"][d]["score"] is not None]
        local.append(
            {
                "interval": old["interval"],
                "score": score,
                "rescored": wid in plan["members"],
                "known_dimensions": known,
                "known_weight_mass": sum(weights["weights"][d] for d in known),
            }
        )
    return {
        "fresh_windows": fresh,
        "local": local,
        "dense": dense_export(items, duration, grid_seconds),
        "event_score_offsets_applied": False,
    }
