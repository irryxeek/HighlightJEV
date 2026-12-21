from itertools import combinations
from random import Random

import pytest
from jev_frontiercut import edit_limits_dp as task


def test_two_uses_of_same_line_not_counted_twice():
    assert task.wins(0b0101) == (2, 0)
    assert task.wins(0b1111) == (4, 2)
    spans = [[x * 2, x * 2 + 1] for x in range(6)]
    masks = [[1] * 6, [2] * 6, [3] * 6]
    scores = task.chapter_bound(spans, masks, [600], "parts")
    assert (scores[600]["parts"], scores[600]["pairs"]) == (4, 1)
    assert task.chapter_bound(spans, masks, [599], "parts") == {}
    with pytest.raises(ValueError):
        task.chapter_bound(spans, masks, [600], "amount")


def test_interview_dynamic_program_matches_all_orders():
    rng = Random(9174)
    for _ in range(70):
        width = [rng.randrange(1, 8) for _ in range(10)]
        starts = [6 * i + rng.randrange(2) for i in range(10)]
        spans = [(a / 100, (a + b) / 100) for a, b in zip(starts, width, strict=True)]
        rng.shuffle(spans)
        masks = [[rng.randrange(256) for _ in spans] for _ in range(3)]
        order = sorted(range(len(spans)), key=lambda i: spans[i])
        schedule = {}
        for path in combinations(order, 6):
            if any(spans[j][0] - spans[i][1] < 0.01 - 1e-9 for i, j in zip(path, path[1:], strict=False)):
                continue
            duration = sum(task.ticks(*spans[i]) for i in path)
            values = [task.wins(mask[path[2 * j]] | mask[path[2 * j + 1]]) for j, mask in enumerate(masks)]
            schedule.setdefault(duration, []).append(tuple(map(sum, zip(*values, strict=True))))
        for measure in ["parts", "pairs"]:
            for targets in [list(range(8, 37)), None]:
                out = task.chapter_bound(spans, masks, targets, measure, gap=0.01)
                ref = (
                    ({3: sum(schedule.values(), [])} if schedule else {})
                    if targets is None
                    else {t: v for t, v in schedule.items() if t in targets}
                )
                assert set(ref) == set(out)
                for t, choices in ref.items():
                    record = out[t]
                    best = max(choices, key=lambda v: v if measure == "parts" else v[::-1])
                    assert (record["parts"], record["pairs"]) == best
                    if targets is not None:
                        assert sum(task.ticks(*spans[i]) for i in record["path"]) == t


def test_touching_two_cells_can_complete_line():
    spans = [(0, 1), (1, 2), (2, 3), (3, 4)]
    opts = task.film_bound(spans, [(0.8, 1.2), (1.8, 3.1)], [300], count=3, blocks=2)
    assert opts[300][3]["count"] == 1
    assert opts[300][3]["mask"] == 1
    assert task.film_bound(spans, [(0.9, 3.1)], [400], count=4, blocks=1)[400][3]["count"] == 1


def test_film_all_possible_endings_against_enumeration():
    rng = Random(1545)
    for _ in range(130):
        n = 10
        count = rng.randint(2, 7)
        blocks = rng.randint(1, count)
        pos = 0
        spans = []
        for _ in range(n):
            pos += rng.choice([0, 0, 1])
            end = pos + rng.randint(2, 5)
            spans.append((pos / 100, end / 100))
            pos = end
        markers = sorted(rng.sample(range(pos), 10))
        anchors = [(a / 100, b / 100) for a, b in zip(markers[::2], markers[1::2], strict=True)]
        priorities = rng.randint(0, 31)
        targets = list(range(3, 35))
        possible = {t: {} for t in targets}
        for combo in combinations(range(n), count):
            if (
                sum(spans[combo[0]]) / (2 * spans[-1][1]) > 0.30
                or sum(spans[combo[-1]]) / (2 * spans[-1][1]) < 0.75
            ):
                continue
            t = sum(task.ticks(*spans[i]) for i in combo)
            if t not in possible:
                continue
            runs = []
            for i in combo:
                x, y = spans[i]
                if runs and runs[-1][1] == x:
                    runs[-1][1] = y
                else:
                    runs.append([x, y])
            if len(runs) != blocks:
                continue
            mask = sum(1 << h for h, (x, y) in enumerate(anchors) if any(a <= x and y <= b for a, b in runs))
            possible[t].setdefault(combo[-1], []).append(mask)
        got = task.film_bound(spans, anchors, targets, required=priorities, count=count, blocks=blocks)

        def score(m, priorities=priorities):
            return ((m & priorities).bit_count(), m.bit_count())

        assert got.keys() == possible.keys()
        for t in targets:
            assert got[t].keys() == possible[t].keys()
            for end, paths in possible[t].items():
                assert score(got[t][end]["mask"]) == max(map(score, paths))
                assert got[t][end]["has_required"] == any((m & priorities) == priorities for m in paths)
