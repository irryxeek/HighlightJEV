import itertools
import math
import random

import pytest
from jev_frontiercut import story_matched_dp as dp


@pytest.mark.parametrize("blocks", [None, 1, 2, 3, 4])
def test_edit_matches_exhaustive_ordered_selection(blocks):
    rng = random.Random(2201)
    for _ in range(30):
        times = [(i, i + rng.randint(1, 3)) for i in range(8)]
        rng.shuffle(times)
        utility = [
            [rng.randrange(-30, 30) / 7 if rng.random() > 0.14 else -math.inf for a, b in times]
            for _ in range(4)
        ]
        target = rng.randrange(4, 11) * 100
        gap = 0.3 if blocks is None else 0
        candidates = []
        for choice in itertools.combinations(sorted(range(len(times)), key=lambda i: times[i]), 4):
            spans = [times[i] for i in choice]
            offsets = [r[0] - lft[1] for lft, r in zip(spans[:-1], spans[1:], strict=True)]
            if min(offsets) < gap or (blocks and 1 + sum(x > 0 for x in offsets) != blocks):
                continue
            cost = sum((b - a) * 100 for a, b in spans)
            val = sum(utility[i][j] for i, j in enumerate(choice))
            if abs(cost - target) <= 100 and math.isfinite(val):
                candidates.append((abs(cost - target), cost, -val))
        if not candidates:
            with pytest.raises(ValueError, match="No matching"):
                dp.select(times, utility, target, blocks=blocks, min_gap=gap, tolerance=100)
        else:
            best = min(candidates)
            result = dp.select(times, utility, target, blocks=blocks, min_gap=gap, tolerance=100)
            assert result["ticks"] == best[1]
            assert result["objective"] == pytest.approx(-best[2])


def test_adjacent_film_run_does_not_spend_another_slot():
    spans = [(0, 1), (1, 2), (2, 3), (4, 5)]
    u = [[7, 1, 1, 1], [0, 6, 5, 0], [0, 0, 12, 5]]
    assert dp.select(spans, u, 300, blocks=1)["path"] == [0, 1, 2]
    assert dp.select(spans, u, 300, blocks=2)["path"] == [0, 1, 3]
    assert dp.select(spans, u, 300, min_gap=0.30)["path"] == [0, 2, 3]


def test_cost_precedes_utility_and_no_padding():
    r = dp.select([(0, 1.5), (0, 1.52)], [[2.0, 25.0]], 151, tolerance=1)
    assert r["ticks"] == 150
    assert dp.ticks(1.220, 1.565) == 35
    with pytest.raises(ValueError):
        dp.select([(0, 1.5), (0, 1.52)], [[2.0, 25.0]], 151)


@pytest.mark.parametrize("val", [float("nan"), float("inf")])
def test_bad_score_is_refused(val):
    with pytest.raises(ValueError):
        dp.select([(0, 1)], [[val]], 100)


def test_interview_counts_cards_and_film_has_none():
    from jev_frontiercut.story_matched_clock import total_ticks

    assert total_ticks("P05", {"ticks": 31600}) == 32800
    assert total_ticks("P08", {"ticks": 23800}) == 23800


def test_bad_scores_and_average_ties():
    from jev_frontiercut.story_matched import ranks

    assert ranks([3, 1, 1, 2]) == [1, 1 / 6, 1 / 6, 2 / 3]
    assert ranks([5, 5, 5]) == [0.5, 0.5, 0.5]
    with pytest.raises(ValueError):
        ranks([0, math.nan])


def test_methods_use_only_the_designated_response():
    from jev_frontiercut.story_matched import curves, story_null

    def bank(x):
        def probability(p):
            return dict(yes=p, no=1 - p, unclear=0.0)

        def row(j):
            scores = {
                k: probability(0.6 + 0.1 * j if k != "hall" else 0.7 - 0.2 * j)
                for k in story_null.ROLE_ORDER["P05"]
            }
            scores.update(guest=probability(x), essential=probability(1 - x))
            return dict(start=j, end=j + 1, asr="same", scores=scores)

        return {k: {"old": [row(0), row(1)], "reversed": [row(0), row(1)]} for k in ["manual", "auto"]}

    a = curves("P05", bank(0.1), [0.8, 0.1], [0.1, 0.8])
    b = curves("P05", bank(0.9), [0.8, 0.1], [0.1, 0.8])
    assert a == b
    assert a["direct"] == [[0, 1]] * 6
    assert a["salience"] == [[1, 0]] * 6
    assert a["manual"] == a["manual_twice"]
    assert a["manual"] != a["wrong"]
    assert a["manual"][2] == [1, 0]


def test_check_chapter_placement_separate_from_footage():
    from jev_frontiercut.story_matched_eval import overlap
    from jev_frontiercut.story_sense_facts import interview

    a = dict(cuts=[[1, 2], [3, 4], [5, 6]], chapters=[{"cuts": [[k, k + 1]]} for k in [1, 3, 5]])
    b = dict(cuts=a["cuts"], chapters=[a["chapters"][1], a["chapters"][0], a["chapters"][2]])
    assert overlap(a, b) == dict(iou=1, seconds=3, matching_slot_seconds=1)
    s = interview(b, {"A1-0-0": (1.1, 1.3), "A1-1-0": (1.45, 1.7), "C1-1-0": (5.1, 5.9)})
    assert s["anywhere"]["counts"] == [3, 3, 1]
    assert s["chapter"]["counts"] == [1, 1, 0]


def test_interview_question_may_not_be_merged_into_answer():
    from jev_frontiercut.story_matched import spans

    cells = [
        dict(start=12 * k, end=12 * k + 12, asr={"inside": x})
        for k, x in enumerate(["Hi.", "Why?", "First", "example.", "Then..."])
    ]
    assert spans(cells) == [[2, 3]]


def test_voice_warning_only_looks_at_selected_words():
    from jev_frontiercut.story_matched_eval import guest_flags

    rows = [
        {"scores": {"guest": dict(yes=y, no=n, unclear=1 - y - n)}}
        for y, n in [(0, 1), (0.2, 0.2), (0.2, 0.6), (0.1, 0.9)]
    ]
    assert guest_flags([[1, 2]], {"example": rows}) == {"example": [2]}
