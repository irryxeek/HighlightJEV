"""Event preference ordering with immutable candidates and local score differences."""

import itertools
import json
import math

from .contracts import Interval, ScoredInterval, dense_export, unique_winner
from .prompts import ANCHORS

VERSION = "EVENT_RELATIVE_QV20_MR20_20261117_V1"
OPTIONS = (
    "A: Event A is more worth keeping for the requested highlights.",
    "B: Event B is more worth keeping for the requested highlights.",
    "Tie: Both have comparable contribution; there is no supported meaningful preference.",
    "Incomparable: A meaningful common comparison standard cannot be established.",
    "U: The sampled visual evidence is insufficient to judge the preference.",
)


def candidate_plan(row, l1, previous_l2, local_scores):
    """Retain every old event/parent; an all-unknown event has no numerical anchor."""
    lookup = {w["interval"]["id"]: w for w in l1}
    if set(local_scores) != set(lookup):
        raise ValueError("Every original window and missing value must be retained")
    seen, candidates = set(), []
    for old in previous_l2["events"]:
        event = old["interval"]
        ids = event["parents"] or [event["id"]]
        parents = [lookup[i] for i in ids]
        if seen.intersection(ids) or len(ids) != len(set(ids)):
            raise ValueError("Event candidates overlap")
        if (
            parents[0]["interval"]["start"] != event["start"]
            or parents[-1]["interval"]["end"] != event["end"]
            or any(
                a["interval"]["end"] != b["interval"]["start"]
                for a, b in zip(parents, parents[1:], strict=False)
            )
        ):
            raise ValueError("Event must contain exactly its contiguous old parents")
        seen.update(ids)
        known = [
            (local_scores[i], lookup[i]["interval"]["end"] - lookup[i]["interval"]["start"])
            for i in ids
            if local_scores[i] is not None
        ]
        anchor = sum(s * dt for s, dt in known) / sum(dt for _, dt in known) if known else None
        candidates.append(
            {"interval": event, "parent_ids": ids, "anchor": anchor, "locked_all_unknown": not bool(known)}
        )
    if seen != set(previous_l2["selected_ids"]):
        raise ValueError("Changed the fixed L2 candidate coverage")
    candidates.sort(key=lambda e: (e["interval"]["start"], e["interval"]["id"]))
    active = [e for e in candidates if e["anchor"] is not None]
    baseline = sorted(active, key=lambda e: (-e["anchor"], e["interval"]["start"], e["interval"]["id"]))
    pairs, questions = [], []
    for number, (a, b) in enumerate(itertools.combinations(active, 2)):
        pair = {"id": f"pair_{number:03d}", "a": a["interval"]["id"], "b": b["interval"]["id"]}
        for direction, left, right in (("ab", a, b), ("ba", b, a)):
            q = comparison_question(row, left["interval"], right["interval"], pair["id"], direction)
            pair[direction] = q["id"]
            questions.append(q)
        pairs.append(pair)
    return {
        "candidates": candidates,
        "baseline_order": [e["interval"]["id"] for e in baseline],
        "local_scores": local_scores,
        "pairs": pairs,
        "questions": questions,
        "formal_questions": len(questions),
        "old_candidate_generation_calls": 0,
    }


def comparison_question(row, a, b, pair, direction):
    if row["dataset"] == "qv":
        if row["query_condition"] != row["query"]:
            raise ValueError("QV comparison must retain the exact original request")
        task = (
            f"User request: {json.dumps(row['query'], ensure_ascii=False)}. "
            "First compare whether the actual events satisfy this request. An unrelated event must not "
            "outrank a relevant event just because it is exciting in general. The request is not evidence "
            "that its content is visible. When both satisfy the request, compare their contribution to "
            "the requested highlights. "
        )
    elif row["dataset"] == "mrhisum":
        task = "The task is to choose the highlights of this video, without an external content query. "
    else:
        raise ValueError("Only the two authorized datasets are supported")
    criteria = " ".join(
        f"{d}: {levels[0]} At the highest contribution: {levels[5]}" for d, levels in ANCHORS.items()
    )
    query = (
        "Use the same full video's sampled visual context as background. Compare ONLY event A="
        f"[{a['start']:.3f}, {a['end']:.3f}) seconds and event B=[{b['start']:.3f}, {b['end']:.3f}) seconds. "
        + task
        + "Which event is more worth keeping? Consider event contribution, not simply its duration, "
        "topic presence, visual intensity, or its position in the video or in this question. "
        "The original five value criteria are: " + criteria + ". "
        "Use criteria relevant to the current content; one clearly supported contribution can justify "
        "a preference and all five need not be strong. Do not infer unheard speech, audio, or actions "
        "outside the sampled evidence. Both events being relevant does not by itself mean a tie. "
        "A preference requires a supported difference; do not force a winner. Distinguish comparable "
        "value (Tie), no common standard (Incomparable), and missing visual evidence (U). "
        "Select one option; do not generate scores, descriptions, or reasons."
    )
    return {
        "id": f"{VERSION}:{row['key']}:{pair}:{direction}",
        "task": "choice",
        "query": query,
        "options": list(OPTIONS),
    }


def pair_decision(pair, responses):
    ab, ba = responses[pair["ab"]], responses[pair["ba"]]
    wa, wb = unique_winner(ab), unique_winner(ba)
    edge, state = None, "direction_disagreement"
    if (wa, wb) in ((0, 1), (1, 0)):
        edge = [pair["a"], pair["b"]] if wa == 0 else [pair["b"], pair["a"]]
        state = "consistent_preference"
    elif wa == wb == 2:
        state = "tie"
    elif wa == wb == 3:
        state = "incomparable"
    elif wa == wb == 4:
        state = "unknown"
    elif wa is None or wb is None:
        state = "probability_tie"
    return pair | {
        "probabilities_ab": ab,
        "probabilities_ba": ba,
        "choice_ab": wa,
        "choice_ba": wb,
        "state": state,
        "edge": edge,
    }


def stable_order(baseline, edges):
    """SCC condensation: preserve old order inside cycles, then stable topological order."""
    if len(set(baseline)) != len(baseline):
        raise ValueError("Duplicate candidate IDs")
    graph = {k: set() for k in baseline}
    for a, b in edges:
        if a not in graph or b not in graph or a == b:
            raise ValueError("Invalid preference edge")
        graph[a].add(b)
    index, low, stack, active, components = {}, {}, [], set(), []

    def visit(v):
        index[v] = low[v] = len(index)
        stack.append(v)
        active.add(v)
        for w in sorted(graph[v]):
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in active:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            group = []
            while True:
                w = stack.pop()
                active.remove(w)
                group.append(w)
                if w == v:
                    break
            components.append(sorted(group, key=baseline.index))

    for v in baseline:
        if v not in index:
            visit(v)
    owner = {v: i for i, group in enumerate(components) for v in group}
    outgoing, indegree = {i: set() for i in range(len(components))}, [0] * len(components)
    for a, bs in graph.items():
        for b in bs:
            i, j = owner[a], owner[b]
            if i != j and j not in outgoing[i]:
                outgoing[i].add(j)
                indegree[j] += 1
    pending, result = set(outgoing), []
    while pending:
        eligible = [i for i in pending if indegree[i] == 0]
        if not eligible:
            raise ValueError("Condensation graph must be acyclic")
        i = min(eligible, key=lambda i: min(baseline.index(v) for v in components[i]))
        result.extend(components[i])
        pending.remove(i)
        for j in outgoing[i]:
            indegree[j] -= 1
    return {
        "order": result,
        "cycles": [c for c in components if len(c) > 1],
        "ignored_cycle_edges": [[a, b] for a, b in edges if owner[a] == owner[b]],
    }


def export_order(plan, order, l1, duration, step):
    """Permute old mean anchors, translate each known local score, never flatten or clip."""
    baseline = plan["baseline_order"]
    if set(order) != set(baseline) or len(order) != len(baseline):
        raise ValueError("Do not add or remove rankable events")
    by_id = {e["interval"]["id"]: e for e in plan["candidates"]}
    anchors = [by_id[k]["anchor"] for k in baseline]
    offsets = {k: anchor - by_id[k]["anchor"] for k, anchor in zip(order, anchors, strict=True)}
    parent_offsets = {
        i: offsets.get(e["interval"]["id"], 0.0) for e in plan["candidates"] for i in e["parent_ids"]
    }
    items, local = [], []
    for window in l1:
        interval = Interval(**window["interval"])
        old = plan["local_scores"][interval.id]
        delta = parent_offsets.get(interval.id, 0.0)
        value = None if old is None else old + delta
        if value is not None and not math.isfinite(value):
            raise ValueError("Nonfinite ranking export")
        items.append(ScoredInterval(interval, {"aggregate": {"score": value}}))
        local.append(
            {
                "interval": window["interval"],
                "old_score": old,
                "ranking_offset": delta,
                "export_score": value,
                "is_candidate": interval.id in parent_offsets,
            }
        )
    return {
        "dense": dense_export(items, duration, step),
        "local": local,
        "event_offsets": offsets,
        "base_order": baseline,
        "relative_order": order,
        "score_semantics": "ranking proxy, not a new ordinal grade or calibrated probability",
    }


def apply_comparisons(plan, responses, l1, duration, step):
    if set(responses) != {q["id"] for q in plan["questions"]}:
        raise ValueError("Require every frozen comparison exactly once")
    decisions = [pair_decision(pair, responses) for pair in plan["pairs"]]
    graph = stable_order(plan["baseline_order"], [d["edge"] for d in decisions if d["edge"]])
    return {
        "decisions": decisions,
        "graph": graph,
        "prediction": export_order(plan, graph["order"], l1, duration, step),
    }
