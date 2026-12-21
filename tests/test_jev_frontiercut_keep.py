import itertools
import math
import random

import pytest
from jev_frontiercut import story_keep as logic
from jev_frontiercut import story_keep_eval as check


@pytest.mark.parametrize("invalid", [[1, 2.3], [-1, 0], [True, 1], [1]])
def test_unchanged_duration_is_an_integer(invalid):
    with pytest.raises(ValueError):
        logic.protect([[0, 0]], invalid)


def test_normalized_envelope():
    for v in (2.0, -2.0, math.inf, math.nan):
        with pytest.raises(ValueError):
            logic.protect([[v]], [0])
    assert logic.protect([[-math.inf]], [1]) == [[-math.inf]]


def test_earlier_candidate_may_be_preserved_in_another_role():
    matrix = [[0.2, 0.8, 0.7], [0, 0, 0.4]]
    mask = [8, 0, 13]
    table = {21: {2: {"path": [0, 2]}}, 22: {2: {"path": [1, 2]}}}
    assert logic.best(table, matrix, mask, 2, 22, 1, True)["path"] == [0, 2]
    assert logic.best(table, matrix, mask, 2, 22, 1, False)["path"] == [1, 2]
    assert logic.best(table, matrix, mask, 2, 22, 0, True)["path"] == [1, 2]
    with pytest.raises(ValueError):
        logic.best(table, matrix, mask, 1, 22, 1, True)


def test_duration_tie_break_and_last_must_match():
    matrix = [[0, 0, 0], [0, 0, 0.25]]
    table = {23: {2: {"path": [1, 2]}}, 21: {2: {"path": [0, 2]}}}
    assert logic.best(table, matrix, [0, 0, 0], 2, 22, 1, True)["ticks"] == 21
    table[23][2]["path"] = [0, 1]
    with pytest.raises(ValueError):
        logic.best(table, matrix, [0, 0, 0], 2, 22, 1, True)


def test_protected_frontier_matches_brute_force():
    rng = random.Random(7321)
    for _ in range(120):
        widths = [rng.randint(1, 7) for _ in range(8)]
        starts = []
        ends = []
        for width in widths:
            start = (ends[-1] if ends else 0) + rng.choice([0, 0, 1])
            starts.append(start)
            ends.append(start + width)
        intervals = [(lo / 100, hi / 100) for lo, hi in zip(starts, ends, strict=True)]
        keep = [rng.choice([0, t]) for t in widths]
        matrix = [[rng.uniform(-1, 1) for _ in widths] for _ in range(3)]
        perm = list(itertools.combinations(range(8), 3))
        ref = rng.choice(perm)

        def parts(path, ends=ends, starts=starts):
            return 1 + sum(ends[i] < starts[j] for i, j in zip(path, path[1:], strict=False))

        def duration(path, widths=widths):
            return sum(widths[j] for j in path)

        center = duration(ref)
        targets = list(range(center - 2, center + 3))
        legal = [p for p in perm if parts(p) == parts(ref) and duration(p) in targets and p[-1] == ref[-1]]
        for protected in (False, True):
            dp = logic.ending.dp.frontiers(
                intervals, logic.protect(matrix, keep) if protected else matrix, targets, parts(ref)
            )
            best = logic.best(dp, matrix, keep, ref[-1], center, 2, protected)

            def rank(path, keep=keep, protected=protected, matrix=matrix, center=center, duration=duration):
                return (
                    sum(keep[j] for j in path) if protected else 0,
                    sum(matrix[i][j] for i, j in enumerate(path)),
                    -abs(duration(path) - center),
                    -duration(path),
                )

            assert tuple(best["path"]) == max(legal, key=rank)


def test_legal_lengths_preserve_the_tighter_bound_for_equal_time():
    assert check.verify_duration(240.41, 240.39, False)
    assert not check.verify_duration(240.41, 240.39, True)
    assert not check.verify_duration(240.30, 240.18, False)
    assert not check.verify_duration(240.51, 240.44, False)
    assert not check.verify_duration(math.nan, 240.3, False)


def test_one_dialogue_cannot_hide_a_lost_explanation():
    x = dict(ending=True, final_clip=True, plot=["end"], count=1, overlap=dict(seconds=90))
    ref = dict(plot=["explanation"])
    fixed = dict(count=1, overlap=dict(seconds=50))
    assert not check.supports(x, ref, fixed)
    x.update(plot=["end", "explanation"], count=2)
    assert check.supports(x, ref, fixed)
    assert not check.supports(dict(x, final_clip=False), ref, fixed)
