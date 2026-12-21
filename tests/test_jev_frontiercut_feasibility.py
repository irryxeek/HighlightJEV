from collections import Counter
from itertools import product

import pytest
from jev_frontiercut import p01_feasibility as check


@pytest.mark.parametrize("limits", [(0, 1), (1, 1), (1, 2), (2, 2)])
def test_exact_counts_match_brute_force_and_multiple_events(limits):
    spans = [[0, 10], [16, 28]]
    events = {"a": [0.5, 1.5, 2.5], "b": [7, 8, 9], "c": [18, 19, 26.5]}
    expected = Counter()
    for lead, r, i, j in product(
        range(limits[0] + 1), range(limits[0] + 1), range(limits[1] + 1), range(limits[1] + 1)
    ):
        n = int(lead == 0) + int(r == 0) + int(i <= 1 and j <= 1)
        expected[lead + r + i + j, n] += 1
    for required in range(2 * sum(limits) + 1):
        r = check.count(spans, events, limits, required)
        assert r["histogram"] == {n: v for (b, n), v in expected.items() if b == required}
        assert r["all_retained"] == expected[required, 3]
        assert r["minimum_seconds"] == 22 - 1.5 * max(b for b, n in expected if n == 3)


def test_do_not_count_split_or_repeated_events():
    with pytest.raises(ValueError):
        check.assign([[0, 10], [10, 20]], {"a": [9, 10, 11]})
    with pytest.raises(ValueError):
        check.assign([[0, 15], [10, 20]], {"a": [9, 10, 11]})
    with pytest.raises(ValueError):
        check.count([[0, 10]], {}, [0], 1)
    with pytest.raises(ValueError):
        check.count([[0, 8]], {}, [2], 1)


def test_contacts_respect_head_and_tail_direction_and_depth():
    plan = dict(
        removed=[[2, 1]],
        required=3,
        ranking=[
            dict(index=0, edge=0, depth=1, safe=0.75),
            dict(index=0, edge=1, depth=1, safe=0.7),
            dict(index=0, edge=0, depth=2, safe=0.5),
        ],
    )
    records = check.collisions([[0, 10]], {"A": [1.5, 6, 9]}, plan)
    assert records == [
        dict(event="A", side="head", depth=2, seconds=1.5, safe=0.5, rank=3),
        dict(event="A", side="tail", depth=1, seconds=0.5, safe=0.7, rank=2),
    ]
