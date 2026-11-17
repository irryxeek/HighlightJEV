"""Deterministic L1/L2/L3 orchestration over an independent-choice backend."""

import math
from dataclasses import dataclass

from .contracts import DIMENSIONS, Interval, ScoredInterval, grade, ranked, unique_winner, windows
from .prompts import compare_question, merge_question, score_question


@dataclass(frozen=True)
class PipelineConfig:
    window_seconds: float = 3.0
    top_per_dimension: int = 2
    coverage_count: int = 2
    unknown_count: int = 1
    max_candidates: int = 16
    max_merge_questions: int = 8
    max_merge_seconds: float = 12.0
    max_comparison_pairs: int = 2

    def __post_init__(self):
        counts = (self.top_per_dimension, self.coverage_count, self.unknown_count, self.max_candidates,
                  self.max_merge_questions, self.max_comparison_pairs)
        if any(type(x) is not int or x < 0 for x in counts):
            raise ValueError("Counts must be nonnegative integers")
        if (not all(math.isfinite(x) for x in (self.window_seconds, self.max_merge_seconds))
                or self.window_seconds <= 0 or self.max_merge_seconds < self.window_seconds):
            raise ValueError("Invalid window/merge duration")
        if self.max_candidates < self.coverage_count + self.unknown_count:
            raise ValueError("Candidate cap must accommodate reserved coverage and unknown quotas")


def score_interval(ask, interval, stage):
    dims = {d: grade(ask(score_question(interval, d, stage))) for d in DIMENSIONS}
    return ScoredInterval(interval, dims)


def run_l1(ask, duration, config):
    return [score_interval(ask, t, "L1") for t in windows(duration, config.window_seconds)]


def candidates(l1, config):
    # Reserve deterministic temporal coverage, then unknowns, then a per-dimension round robin.
    timeline = sorted(l1, key=lambda x: x.interval.start)
    selected = {}

    def add(item):
        if len(selected) < config.max_candidates:
            selected.setdefault(item.interval.id, item)

    for i in range(min(config.coverage_count, len(timeline))):
        add(timeline[min(len(timeline) - 1, int((i + 0.5) * len(timeline) / config.coverage_count))])
    for item in [x for x in timeline if x.score is None][:config.unknown_count]:
        add(item)
    per_dimension = {
        d: sorted([x for x in l1 if x.dimensions[d]["score"] is not None],
                  key=lambda x, d=d: (-x.dimensions[d]["score"], x.interval.start))
        for d in DIMENSIONS
    }
    for rank in range(config.top_per_dimension):
        for d in DIMENSIONS:
            if rank < len(per_dimension[d]):
                add(per_dimension[d][rank])
    return sorted(selected.values(), key=lambda x: x.interval.start)


def run_l2(ask, l1, config):
    chosen = candidates(l1, config)
    # Freeze all original adjacency pairs first. Never bridge unselected time gaps.
    pairs = [(a, b) for a, b in zip(chosen, chosen[1:], strict=False)
             if abs(a.interval.end - b.interval.start) < 1e-8
             and b.interval.end - a.interval.start <= config.max_merge_seconds]
    decisions, edges = [], set()
    for a, b in pairs[:config.max_merge_questions]:
        p = ask(merge_question(a.interval, b.interval))
        merge = unique_winner(p) == 0
        decisions.append({"a": a.interval.id, "b": b.interval.id, "probabilities": list(p), "merge": merge})
        if merge:
            edges.add((a.interval.id, b.interval.id))
    groups = []
    for item in chosen:
        if (groups and (groups[-1][-1].interval.id, item.interval.id) in edges
                and item.interval.end - groups[-1][0].interval.start <= config.max_merge_seconds):
            groups[-1].append(item)
        else:
            groups.append([item])
    events = []
    for group in groups:
        if len(group) == 1:
            events.append(group[0])
        else:
            ids = tuple(x.interval.id for x in group)
            interval = Interval("m:" + "+".join(ids), group[0].interval.start, group[-1].interval.end, ids)
            events.append(score_interval(ask, interval, "L2"))
    return ranked(events), decisions, [x.interval.id for x in chosen]


def run_l3(ask, l2, config, budget_seconds):
    order = list(l2)
    # Freeze disjoint adjacent pairs in a prefix just beyond the playback budget.
    prefix, duration = [], 0.0
    for i, item in enumerate(order):
        prefix.append(i)
        duration += item.interval.duration
        if duration > budget_seconds and len(prefix) % 2 == 0:
            break
    pairs = [(i, i + 1) for i in prefix[::2] if i + 1 < len(prefix)
             and order[i].dominant is not None and order[i].dominant == order[i + 1].dominant]
    results = []
    for i, j in pairs[:config.max_comparison_pairs]:
        a, b = order[i], order[j]
        # No response or previous scores/ranks are inserted into the reverse question.
        ab = ask(compare_question(a.interval, b.interval, a.dominant, "ab"))
        ba = ask(compare_question(b.interval, a.interval, a.dominant, "ba"))
        wa, wb = unique_winner(ab), unique_winner(ba)
        swap = wa == 1 and wb == 0
        if swap:
            order[i], order[j] = b, a
        results.append({"a": a.interval.id, "b": b.interval.id, "criterion": a.dominant,
                        "ab": list(ab), "ba": list(ba), "swap": swap,
                        "consistent_winner": (wa, wb) in ((0, 1), (1, 0))})
    return order, results
