import math
import random
from itertools import combinations

import pytest
from jev_frontiercut import p01_handoff_eval as basket
from jev_frontiercut import p01_handoff_plan as score
from jev_frontiercut import story_tolerance as tol


def proof(y):
    return {"p": {"yes": y, "no": 1 - y, "unclear": 0}}


def test_only_allowed_clips_may_be_chosen_after_shortlist():
    take = {"1": proof(0.4), "2": proof(0.8)}
    action = {"1": proof(0.9), "2": proof(0.1)}
    order = [0.4, -0.8, 0.05]
    result = score.rank(order, [2, 1], take, action, action)
    assert result["original"] == order
    assert result["same_pool"] == [-2, -0.8, 0.05]
    assert result["outcome"] == pytest.approx([-2, -0.2, 0.6])
    assert result["complete"] == pytest.approx([-2, 0.8, -0.8])
    assert result["split"] == pytest.approx([-2, -0.2, -0.8])
    with pytest.raises(ValueError):
        score.rank(order, [2, 2], take, action, action)


def test_predeclared_count_and_score_both_matter():
    def result(n, s):
        return dict(passed=list(range(n)), score=s)

    orig = {"8": result(4, 7), "17": result(6, 9)}
    after = {"8": result(4, 7), "17": result(7, 10)}
    assert basket.satisfies(orig, after)
    assert not basket.satisfies(orig, {**after, "8": result(5, 6)})
    assert not basket.satisfies(orig, {**after, "17": result(6, 10)})
    assert not basket.satisfies(orig, {**after, "17": result(7, 9)})
    with pytest.raises(ValueError):
        basket.satisfies(orig, {"8": result(4, 7)})


def test_band_prefers_highest_utility_then_exact_then_shorter():
    spans = [[0, 1], [2, 3.1], [4, 4.9]]
    assert tol.band(spans, [[1, 1, 1]], 100, 10)["path"] == [0]
    assert tol.band(spans, [[1, 2, 2]], 100, 10)["path"] == [2]
    assert tol.band(spans, [[1, 3, 2]], 100, 10)["path"] == [1]
    assert tol.band(spans, [[1, 3, 2]], 100, 0)["path"] == [0]
    with pytest.raises(ValueError):
        tol.band(spans, [[1, 3, 2]], 100, -1)
    with pytest.raises(ValueError):
        tol.band(spans, [[1, 3, 2]], 50, 4)
    with pytest.raises(ValueError):
        tol.band(spans, [[1, 3]], 100, 2)


def test_time_band_matches_independent_exhaustive_search():
    rng = random.Random(515)
    for _ in range(17):
        intervals = [[i, round(i + rng.choice([0.7, 0.81, 0.86, 1.3]), 2)] for i in range(8)]
        scores = [[rng.randint(-10, 10) for _ in intervals] for _ in range(3)]
        candidates = []
        for c in combinations(range(len(intervals)), 3):
            if any(
                intervals[j][0] - intervals[i][1] < 0.3 - 1e-9 for i, j in zip(c[:-1], c[1:], strict=True)
            ):
                continue
            width = sum(tol.dp.ticks(*intervals[i]) for i in c)
            if 218 <= width <= 302:
                candidates.append((sum(scores[j][i] for j, i in enumerate(c)), -abs(width - 260), -width))
        if not candidates:
            with pytest.raises(ValueError):
                tol.band(intervals, scores, 260, 42)
        else:
            val, _, neg = max(candidates)
            got = tol.band(intervals, scores, 260, 42)
            assert len(got["path"]) == 3 and set(got["path"]) <= set(range(8))
            assert math.isclose(got["objective"], val) and got["ticks"] == -neg


def test_hybrid_only_replaces_the_requested_chapter():
    x = {"auto": [[i] for i in range(6)], "auto_reverse": [[i + 10] for i in range(6)]}
    assert tol.hybrid(x, "auto", "010") == [[0], [1], [12], [13], [4], [5]]
    with pytest.raises(ValueError):
        tol.hybrid(x, "auto", "112")
