"""Full-video event construction, sparse comparisons and first local scoring.

This module accepts no previous local judgments, candidate lists or predictions.
Only the final export accepts independently frozen full-video importance weights.
"""

import copy
import json
import math
from dataclasses import asdict

from .contracts import DIMENSIONS, Interval, ScoredInterval, dense_export, grade, probabilities, unique_winner
from .contracts import windows as time_windows
from .event_context_score import BASELINE, GUIDANCE
from .event_rank import comparison_question, pair_decision, stable_order
from .prompts import merge_question, score_question
from .qa_weighted_full import window_scores

VERSION = "FULL_EVENT_FIRST_QV20_MR20_20261117_V1"
PRIMARY = "FIRST_EVENT_SCORE"
WINDOW_SECONDS = 3.0
MAX_EVENT_SECONDS = 12.0
SEGMENTATION_GUIDANCE = (
    " This is exhaustive, query-independent segmentation of the entire video. "
    "Judge only event or process continuity, not highlight value, importance, or relevance to a request. "
    "Every interval will remain in the partition, including unimportant or uncertain footage."
)
RELATION_GUIDANCE = (
    " Event rows are [event_id,start_seconds,end_seconds], listed chronologically, not by value. "
    "Direct relation rows are [other_event_id,state] and concern only the target event. "
    "target_preferred means a supported preference for the target event; preferred_over_target "
    "means a supported preference for the other event; tie means comparable contribution; "
    "incomparable means no meaningful common comparison standard; unknown means insufficient evidence; "
    "direction_disagreement means the two question directions conflict; probability_tie means "
    "an option winner was not unique; unresolved_cycle means the preference belongs to a directed cycle. "
    "Only the first two states express a preference. Unlisted relations were not compared. "
    "No transitive relation, numerical rank, total order, or prior local grade is supplied."
)


def _json_copy(value):
    return json.loads(json.dumps(value, allow_nan=False))


def _query(row):
    if row["dataset"] == "qv":
        if row["query_condition"] != row["query"]:
            raise ValueError("QV must retain the exact original query")
        return row["query"]
    if row["dataset"] != "mrhisum":
        raise ValueError("Only the two authorized datasets are supported")
    return None


def _windows(duration):
    return [_json_copy(asdict(t)) for t in time_windows(duration, WINDOW_SECONDS)]


def mergesort_bound(n):
    """Worst number of unordered comparisons in balanced binary mergesort."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError("Event count must be a nonnegative integer")
    if n < 2:
        return 0
    height = (n - 1).bit_length()
    return n * height - (1 << height) + 1


def initial_plan(row):
    """Freeze every original three-second window and every adjacent boundary."""
    _query(row)
    intervals = _windows(row["duration"])
    questions = []
    for a, b in zip(intervals, intervals[1:], strict=False):
        q = merge_question(Interval(**a), Interval(**b))
        q["id"] = f"{VERSION}:{row['key']}:merge:{a['id']}:{b['id']}"
        q["query"] += SEGMENTATION_GUIDANCE
        questions.append({"a": a["id"], "b": b["id"], "question": q})
    comparison_calls = 2 * mergesort_bound(len(intervals))
    score_calls = len(intervals) * len(DIMENSIONS)
    return {
        "version": VERSION,
        "key": row["key"],
        "duration": row["duration"],
        "window_seconds": WINDOW_SECONDS,
        "max_event_seconds": MAX_EVENT_SECONDS,
        "windows": intervals,
        "questions": questions,
        "merge_calls": len(questions),
        "max_comparison_calls": comparison_calls,
        "score_calls": score_calls,
        "max_attempts": len(questions) + comparison_calls + score_calls,
    }


def _validate_events(intervals, events, duration):
    if intervals != _windows(duration):
        raise ValueError("The original full three-second window grid changed")
    if not events:
        raise ValueError("The full partition must retain every window")
    by_window = {t["id"]: t for t in intervals}
    seen, ids = [], set()
    previous_end = 0.0
    for event in events:
        t = event["interval"]
        Interval(**t)
        members = event["parent_ids"]
        if t["id"] in ids or not members or len(set(members)) != len(members):
            raise ValueError("Duplicate event or invalid event parents")
        ids.add(t["id"])
        if any(w not in by_window for w in members):
            raise ValueError("An event contains an absent original window")
        parents = [by_window[w] for w in members]
        if (
            t["start"] != previous_end
            or t["start"] != parents[0]["start"]
            or t["end"] != parents[-1]["end"]
            or t["end"] - t["start"] > MAX_EVENT_SECONDS
            or list(t["parents"]) != members
            or any(a["end"] != b["start"] for a, b in zip(parents, parents[1:], strict=False))
        ):
            raise ValueError("Events must be contiguous, nonoverlapping and at most twelve seconds")
        seen.extend(members)
        previous_end = t["end"]
    if seen != [t["id"] for t in intervals] or previous_end != duration:
        raise ValueError("The partition must cover every original window exactly once")


def assemble_partition(plan, answers):
    """Greedy continuity grouping; uncertain boundaries and the length cap split."""
    intervals, entries = plan["windows"], plan["questions"]
    if intervals != _windows(plan["duration"]):
        raise ValueError("The original full three-second window grid changed")
    adjacent = [(a["id"], b["id"]) for a, b in zip(intervals, intervals[1:], strict=False)]
    if [(q["a"], q["b"]) for q in entries] != adjacent:
        raise ValueError("Exactly every adjacent boundary must be judged once")
    expected = {q["question"]["id"] for q in entries}
    if len(expected) != len(entries) or set(answers) != expected:
        raise ValueError("Exactly one answer for every boundary is required")
    groups, decisions = [[intervals[0]]], []
    for entry, t in zip(entries, intervals[1:], strict=True):
        p = list(probabilities(answers[entry["question"]["id"]], 3))
        winner = unique_winner(p)
        model_merge = winner == 0
        forced = model_merge and t["end"] - groups[-1][0]["start"] > MAX_EVENT_SECONDS
        merge = model_merge and not forced
        state = {0: "continuous", 1: "distinct", 2: "unknown", None: "probability_tie"}[winner]
        decisions.append(
            {
                "a": entry["a"],
                "b": entry["b"],
                "question_id": entry["question"]["id"],
                "probabilities": p,
                "state": state,
                "model_merge": model_merge,
                "merge": merge,
                "forced_max_duration_boundary": forced,
            }
        )
        if merge:
            groups[-1].append(t)
        else:
            groups.append([t])
    events = []
    for i, group in enumerate(groups):
        members = [t["id"] for t in group]
        interval = Interval(f"e{i:05d}", group[0]["start"], group[-1]["end"], tuple(members))
        events.append({"interval": _json_copy(asdict(interval)), "parent_ids": members})
    _validate_events(intervals, events, plan["duration"])
    return {
        "version": VERSION,
        "duration": plan["duration"],
        "windows": copy.deepcopy(intervals),
        "events": events,
        "decisions": decisions,
        "coverage": {
            "complete": True,
            "window_count": len(intervals),
            "event_count": len(events),
            "start": 0.0,
            "end": plan["duration"],
            "covered_seconds": sum(e["interval"]["end"] - e["interval"]["start"] for e in events),
            "each_window_exactly_once": True,
        },
    }


def rank_events(row, events, ask):
    """Use stable mergesort to schedule sparse AB/BA questions, retaining abstentions."""
    _query(row)
    _validate_events(_windows(row["duration"]), events, row["duration"])
    baseline = [e["interval"]["id"] for e in events]
    positions = {eid: i for i, eid in enumerate(baseline)}
    by_id = {e["interval"]["id"]: e["interval"] for e in events}
    questions, responses, decisions, cached = [], {}, [], {}

    def compare(left, right):
        a, b = sorted((left, right), key=positions.__getitem__)
        key = (a, b)
        if key not in cached:
            pair = {"id": f"pair:{a}:{b}", "a": a, "b": b}
            for direction, x, y in (("ab", a, b), ("ba", b, a)):
                q = comparison_question(row, by_id[x], by_id[y], pair["id"], direction)
                q["id"] = f"{VERSION}:{row['key']}:{pair['id']}:{direction}"
                pair[direction] = q["id"]
                questions.append(q)
                responses[q["id"]] = list(probabilities(ask(copy.deepcopy(q)), 5))
            decision = pair_decision(pair, responses)
            decisions.append(decision)
            cached[key] = decision
        decision = cached[key]
        # Chronology only advances the algorithm; it is never a preference edge.
        return decision["edge"][0] if decision["edge"] else a

    def merge_sort(ids):
        if len(ids) < 2:
            return ids
        middle = len(ids) // 2
        left, right = merge_sort(ids[:middle]), merge_sort(ids[middle:])
        i = j = 0
        result = []
        while i < len(left) and j < len(right):
            if compare(left[i], right[j]) == left[i]:
                result.append(left[i])
                i += 1
            else:
                result.append(right[j])
                j += 1
        return result + left[i:] + right[j:]

    algorithm_order = merge_sort(baseline)
    bound = 2 * mergesort_bound(len(events))
    if len(questions) > bound or len(responses) != len(questions):
        raise ValueError("Sparse comparison budget or unique-question contract failed")
    graph = stable_order(baseline, [d["edge"] for d in decisions if d["edge"]])
    return {
        "version": VERSION,
        "decisions": decisions,
        "graph": graph,
        "algorithm_order": algorithm_order,
        "questions": questions,
        "responses": responses,
        "formal_questions": len(questions),
        "max_comparison_calls": bound,
        "unresolved_algorithm_tiebreak": "chronological_only_not_a_preference",
        "display_order_is_not_a_total_preference_order": True,
    }


def _direct_relations(events, ranking):
    baseline = [e["interval"]["id"] for e in events]
    positions = {eid: i for i, eid in enumerate(baseline)}
    aliases = {eid: f"E{i + 1}" for i, eid in enumerate(baseline)}
    decisions, seen = ranking["decisions"], set()
    for saved in decisions:
        pair = {k: saved[k] for k in ("id", "a", "b", "ab", "ba")}
        key = frozenset((pair["a"], pair["b"]))
        if len(key) != 2 or not key <= set(baseline) or key in seen or pair["ab"] == pair["ba"]:
            raise ValueError("Invalid or duplicate direct comparison")
        seen.add(key)
        p = {
            pair["ab"]: list(probabilities(saved["probabilities_ab"], 5)),
            pair["ba"]: list(probabilities(saved["probabilities_ba"], 5)),
        }
        if pair_decision(pair, p) != saved:
            raise ValueError("Saved preference differs from its AB/BA probabilities")
    graph = stable_order(baseline, [d["edge"] for d in decisions if d["edge"]])
    if ranking["graph"] != graph:
        raise ValueError("Saved graph differs from the direct preference graph")
    ignored = {tuple(edge) for edge in graph["ignored_cycle_edges"]}
    direct = {eid: [] for eid in baseline}
    for saved in decisions:
        for target, other in ((saved["a"], saved["b"]), (saved["b"], saved["a"])):
            state = saved["state"]
            if saved["edge"]:
                if tuple(saved["edge"]) in ignored:
                    state = "unresolved_cycle"
                else:
                    state = "target_preferred" if saved["edge"][0] == target else "preferred_over_target"
            direct[target].append((other, state))
    return aliases, {
        eid: [[aliases[other], state] for other, state in sorted(rows, key=lambda r: positions[r[0]])]
        for eid, rows in direct.items()
    }


def build_score_plan(row, partition, ranking):
    """Append only explicit target-event relations to every first scoring question."""
    query = _query(row)
    intervals, events = partition["windows"], partition["events"]
    _validate_events(intervals, events, row["duration"])
    aliases, direct = _direct_relations(events, ranking)
    table = [[aliases[e["interval"]["id"]], e["interval"]["start"], e["interval"]["end"]] for e in events]
    members = {wid: e["interval"]["id"] for e in events for wid in e["parent_ids"]}
    entries = []
    for t in intervals:
        eid = members[t["id"]]
        context = {
            "events": table,
            "target_event": aliases[eid],
            "direct_relations": direct[eid],
            "unlisted_relations": "not_compared",
        }
        suffix = RELATION_GUIDANCE + GUIDANCE + json.dumps(context, separators=(",", ":"), ensure_ascii=False)
        for dimension in DIMENSIONS:
            q = score_question(Interval(**t), dimension, stage=VERSION, query=query)
            q["id"] = f"{VERSION}:{row['key']}:score:{t['id']}:{dimension}"
            q["query"] += suffix
            entries.append({"window": t["id"], "dimension": dimension, "event": aliases[eid], "question": q})
    return {
        "version": VERSION,
        "condition": PRIMARY,
        "duration": row["duration"],
        "windows": copy.deepcopy(intervals),
        "events": table,
        "members": {wid: aliases[eid] for wid, eid in members.items()},
        "direct_relations": {aliases[eid]: rows for eid, rows in direct.items()},
        "entries": entries,
        "formal_questions": len(entries),
        "first_score_calls": len(entries),
        "old_scores_in_prompt": False,
        "display_or_algorithm_order_in_prompt": False,
        "derived_preferences_in_prompt": False,
        "all_windows_scored_once": True,
    }


def export_scores(plan, responses, weights, duration, grid_seconds):
    """Export exclusively new five-dimensional judgments over the entire video."""
    if plan["windows"] != _windows(duration):
        raise ValueError("The first-score export must retain the complete original grid")
    entries = plan["entries"]
    expected_pairs = {(t["id"], d) for t in plan["windows"] for d in DIMENSIONS}
    actual_pairs = [(e["window"], e["dimension"]) for e in entries]
    expected_ids = {e["question"]["id"] for e in entries}
    if (
        set(actual_pairs) != expected_pairs
        or len(actual_pairs) != len(expected_pairs)
        or len(expected_ids) != len(entries)
        or set(responses) != expected_ids
    ):
        raise ValueError("Exactly one fresh response per original window and dimension is required")
    lookup = {(e["window"], e["dimension"]): responses[e["question"]["id"]] for e in entries}
    fresh, local, items = [], [], []
    for t in plan["windows"]:
        interval = Interval(**t)
        window = ScoredInterval(interval, {d: grade(lookup[t["id"], d]) for d in DIMENSIONS}).as_dict()
        window["interval"] = copy.deepcopy(t)
        score = window_scores(window, weights)[BASELINE]
        if score is not None and (not math.isfinite(score) or not 0 <= score <= 5):
            raise ValueError("Fresh weighted grade left the original zero-to-five scale")
        known = [d for d in DIMENSIONS if window["dimensions"][d]["score"] is not None]
        fresh.append(window)
        local.append(
            {
                "interval": copy.deepcopy(t),
                "score": score,
                "first_scored": True,
                "known_dimensions": known,
                "known_weight_mass": sum(weights["weights"][d] for d in known),
            }
        )
        items.append(ScoredInterval(interval, {"weighted": {"score": score}}))
    return {
        "condition": PRIMARY,
        "fresh_windows": fresh,
        "local": local,
        "dense": dense_export(items, duration, grid_seconds),
        "all_windows_first_scored": True,
        "old_score_fallback_used": False,
        "event_score_offsets_applied": False,
    }
