import copy
import itertools

import pytest
from jev_frontiercut import p01_budget as p
from jev_frontiercut import p01_budget_eval as audit


def edge(head=(0.02, 0.12, 0.65, 0.08, 0.04, 0.09), tail=(0.01, 0.02, 0.12, 0.18, 0.57, 0.1)):
    probs = {k: dict(zip(p.loc.OPTIONS, v, strict=True)) for k, v in [("head", head), ("tail", tail)]}
    best = [p.loc.locate(r) for r in probs.values()]
    return dict(shift=0, blocks=best, instruction=p.loc.actions(*best), probabilities=probs)


def test_cumulative_safety_leaves_unknown_out():
    item = edge()
    scores = p.choices(item, 2)
    assert [x["safe"] for x in scores] == pytest.approx([0.89, 0.77, 0.33, 0.15])
    assert [x["depth"] for x in scores] == [1, 2, 1, 2]


def test_ambiguous_conflict_and_tied_keep_both():
    for item in [
        edge(head=(0, 0, 0, 0, 1, 0), tail=(1, 0, 0, 0, 0, 0)),
        edge(head=(0, 0, 0, 0, 0, 1)),
        edge(head=(0.5, 0.5, 0, 0, 0, 0)),
    ]:
        assert not p.choices(item, 2)
        assert p.allocate([item], 1)["removed"] == [[0, 0]]


def test_reallocate_preserves_clip_order_and_count():
    a = edge()
    b = edge(head=(0.19, 0.16, 0.22, 0.02, 0.20, 0.21))
    rows = [a, b]
    before = copy.deepcopy(rows)
    assert p.allocate(rows, 1)["removed"] == [[1, 0], [1, 0]]
    assert p.allocate(rows, 2)["removed"] == [[2, 0], [0, 0]]
    assert p.trim([[0, 9.5], [10, 19.5]], p.allocate(rows, 2)["removed"]) == [[3, 9.5], [10, 19.5]]
    assert rows == before


def test_greedy_matches_optimal_at_fixed_cost():
    rows = [
        edge(tail=(0, 0, 0.8, 0.1, 0.1, 0)),
        edge(head=(0.6, 0.1, 0.1, 0.1, 0.1, 0), tail=(0, 0, 0.75, 0.2, 0.05, 0)),
    ]
    allocation = p.allocate(rows, 2)
    assert allocation["required"] == 3
    seen = [p.choices(r, 2) for r in rows]
    total = sum(r["safe"] for r in allocation["ranking"][:3])
    options = []
    for mask in itertools.product(range(3), repeat=4):
        if sum(mask) == 3:
            options.append(
                sum(
                    opt["safe"]
                    for i, items in enumerate(seen)
                    for opt in items
                    if opt["depth"] <= mask[2 * i + opt["edge"]]
                )
            )
    assert total == pytest.approx(max(options))


def test_guard_original_and_interior():
    with pytest.raises(ValueError):
        p.trim([[0, 9.5]], [[1, 3]])
    with pytest.raises(ValueError):
        p.trim([[0, 7]], [[2, 2]])
    with pytest.raises(ValueError):
        p.allocate([dict(edge(), shift=1.5)], 1)
    with pytest.raises(ValueError):
        p.choices(dict(edge(), blocks=["A", "A"]), 1)


def test_success_requires_all_uncut_events_and_all_three_wins():
    def grade(value, ids):
        return dict(score=value, passed=ids, metrics=dict(useful_seconds=6))

    v = {k: grade(1, ["e"]) for k in ["uncut", "uniform", "locator", "two_shift"]}
    assert audit.changes(dict(v, two=grade(2, ["e"])), "two")["pass_rule"]
    assert not audit.changes(dict(v, two=grade(2, ["f"])), "two")["pass_rule"]
    assert not audit.changes(dict(v, two=grade(1, ["e"])), "two")["pass_rule"]
