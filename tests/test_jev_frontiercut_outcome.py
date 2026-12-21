"""Exercise conditional endings, prefix attribution and repeat-frame identity."""

import itertools
import math
import random

import pytest

from jev_frontiercut import p01_restart_trace as trail
from jev_frontiercut import p01_tail as follow
from jev_frontiercut import story_ending_dp as solver
from jev_frontiercut import story_scope as scope
from jev_frontiercut import story_scope_eval as dialogue


def brute(intervals, utility, blocks, ticks):
    result = {t: {} for t in ticks}
    for path in itertools.combinations(range(len(intervals)), len(utility)):
        if 1 + sum(intervals[i][1] != intervals[j][0] for i, j in zip(path, path[1:])) != blocks:
            continue
        duration = sum(solver.ticks(*intervals[i]) for i in path)
        score = math.fsum(utility[j][i] for j, i in enumerate(path))
        if duration not in ticks or not math.isfinite(score):
            continue
        result[duration][path[-1]] = max(result[duration].get(path[-1], -math.inf), score)
    return result


def test_every_ending_and_duration_matches_exhaustive_search():
    gen = random.Random(1082)
    for _ in range(160):
        n = gen.randrange(2, 10)
        k = gen.randrange(1, n + 1)
        b = gen.randrange(1, k + 1)
        intervals = []
        end = 0
        for i in range(n):
            start = end + gen.choice([0, 0, 1])
            end = start + gen.randint(1, 3)
            intervals.append([start / 100, end / 100])
        utility = [[gen.choice([-math.inf, -2, -1, 0, 1, 1, 2]) for _ in range(n)] for _ in range(k)]
        targets = list(range(1, 3 * k + 1))
        actual = solver.frontiers(intervals, utility, targets, b)
        for t, expected in brute(intervals, utility, b, targets).items():
            assert expected == {i: x["objective"] for i, x in actual[t].items()}


def test_early_tie_order_and_explicit_ending():
    data = {5: {"objective": 2}, 4: {"objective": 2}, 2: {"objective": 1.95}, 0: {"objective": 1}}
    ranks = [0.9, 0.99, 0.8, 0.3, 0.4, 0.5]
    assert solver.decide(data, ranks, [0.4, 0.3, 0.2, 0.1, 0.05, 0]) == dict(
        joint=4, unpenalized=2, jev=0, latest=5
    )
    ranks[4] = ranks[5] = ranks[0]
    assert solver.decide(data, ranks, [0] * 6)["jev"] == 4


def test_reject_overlapping_sources():
    with pytest.raises(ValueError, match="ending"):
        solver.frontiers([(1, 3), (2, 5)], [[0.4, 0.3]], [10], 1)


def test_selected_vs_incidental_and_open_end():
    event = dict(x=(2, 2.0), y=(3, 3.0), z=(4, 4.0))
    assert trail.prefix(event, [2], {2: (1, 4)}) == dict(core=["x"], margin=["y"], count=2)
    with pytest.raises(ValueError, match="Repeated"):
        trail.prefix(event, [2, 2], {2: (1, 4)})


@pytest.mark.parametrize("arm", follow.MODES)
def test_duplicate_frames_are_independent_message_blocks(arm, monkeypatch):
    def observe(*_):
        fs = [dict(path=str(i)) for i in range(15)]
        body = [dict(type="text", text="AFTER")] + [
            dict(type="image_url", image_url=dict(url=f["path"])) for f in fs[-5:]
        ]
        return {"messages": [{"content": body}]}, fs

    monkeypatch.setattr(follow.old.flank, "observe", observe)
    order = follow.MODES[arm]
    message, imgs = follow.present([], 0, order)
    body = message["messages"][0]["content"][1:]
    assert len(set(map(id, body))) == len(order)
    assert [x["image_url"]["url"] for x in body] == [str(10 + i) for i in order]
    assert [x["path"] for x in imgs[:10]] == list(map(str, range(10)))


def test_outside_spoken_words_not_leaked_by_mask():
    x = {"quoted": {"short": dict(inside="main", before="begin", after="end")}}
    assert scope.speech(x, "only") == dict(inside="main", before="", after="")
    assert scope.speech(x, "brief") == x["quoted"]["short"]


def test_scope_interaction_and_required_controls():
    values = {"short": 2, "long": 3, "only": 1, "brief": 4, "marked": 6}
    series = {k: [[v, 1]] * 5 for k, v in values.items()}
    report = dialogue.compare(series)
    assert report["interaction"] == [1] * 5
    assert report["supports_long"]
    series["marked"][2] = [5, 0]
    assert not dialogue.compare(series)["supports_long"]
    series.pop("only")
    with pytest.raises(ValueError, match="Incomplete"):
        dialogue.compare(series)


def test_order_needs_both_lengths_and_direct_targets():
    from jev_frontiercut.p01_tail_eval import rules

    controls = ("reverse", "first", "last")
    regular = {"core": ["x", "y"], "score": 6.0}
    weaker = {"core": ["x"], "score": 5.0}
    rows = {k: dict(trail=regular, single=regular, **{m: weaker for m in controls}) for k in ("8", "17")}
    assert rules(rows) == dict(order=True, single=True)
    rows["17"]["last"] = dict(regular, score=4.0)
    assert not rules(rows)["order"]
    rows["8"]["single"] = dict(weaker, score=9.0, margin=["b", "c"])
    assert not rules(rows)["single"]
