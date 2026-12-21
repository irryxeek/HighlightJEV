"""Decision and legal edit invariants with made-up timelines."""

from copy import deepcopy

import pytest
from jev_frontiercut import story_replace as task
from jev_frontiercut import story_replace_ask as ask
from jev_frontiercut import story_replace_decide as decide
from jev_frontiercut import story_replace_eval as review


def answer(a, b):
    return dict(scores=dict(first=a, second=b, abstain=1 - a - b))


@pytest.mark.parametrize(
    "first,second,tag",
    [
        ((0.6, 0.1), (0.1, 0.7), "original"),
        ((0.1, 0.6), (0.7, 0.1), "alternate"),
        ((0.6, 0.1), (0.7, 0.1), "disputed"),
        ((0.1, 0.6), (0.1, 0.7), "disputed"),
        ((0.1, 0.1), (0.2, 0.1), "abstain"),
        ((0.5, 0.5), (0.5, 0.5), "disputed"),
        ((0.1, 0.1), (0.7, 0.1), "disputed"),
    ],
)
def test_identity_not_display_position(first, second, tag):
    record = decide.verdict([answer(*first), answer(*second)])
    assert record["decision"] == tag
    if tag == "alternate":
        assert record["margin"] == pytest.approx(0.3)


def test_partial_or_invalid_confidence_fails_closed():
    with pytest.raises(ValueError):
        decide.verdict([answer(0.8, 0.3), answer(0.1, 0.7)])
    with pytest.raises(ValueError):
        decide.verdict([answer(0.7, 0.2)])


def test_only_one_stable_winner_uses_minimum_margin_then_time():
    data = {"a": dict(decision="original", margin=0.9, index=0)}
    assert decide.strongest(data) is None
    data.update(
        b=dict(decision="alternate", margin=0.3, index=5), c=dict(decision="alternate", margin=0.3, index=2)
    )
    assert decide.strongest(data) == "c"


def rows(n=20):
    return [
        dict(
            start=i * 20,
            end=i * 20 + 20,
            asr=dict(inside=str(i), before="hidden", after="hidden"),
            frames=[dict(path=f"{i}_{k}") for k in range(8)],
            scores={k: dict(yes=0.8, no=0.1, unclear=0.1) for k in [*task.prev.VISIBLE, "playable", "story"]},
        )
        for i in range(n)
    ]


def test_matched_duration_and_disjoint_order():
    data = rows()
    seq = [[0, 0], [2, 2], [4, 4]]
    assert task.fits(data, seq, 1, [1, 1])
    for option in [[0, 0], [2, 2], [4, 4], [5, 5], [1, 2], [1, 0]]:
        assert not task.fits(data, seq, 1, option)
    data[1]["end"] -= 5.01
    assert not task.fits(data, seq, 1, [1, 1])


def test_swap_context_is_identical_and_clips_use_eight_frames():
    obs = rows()
    slot = dict(before=[0, 1], original=[3, 4], alternate=[5, 5], after=[8, 10], goal="edit")
    left, right = [ask.packet("film", obs, slot, key) for key in ask.ORDERS]
    a = left[1]
    assert right[1] == a[:8] + a[16:24] + a[8:16] + a[24:]
    assert len(a) == 32 and "hidden" not in str(left[0])
    assert [f["path"] for f in a[16:24]] == [f"5_{k}" for k in range(8)]
    assert len(ask.packet("talk", obs, dict(slot, after=None), ask.ORDERS[0])[1]) == 24


def test_film_swap_changes_exactly_one_position_and_updates_merging():
    data = rows(22)
    source = task.base.film.pick(data[::2])
    for beat in source["beats"]:
        beat["index"] *= 2
    old = deepcopy(source)
    p = task.replace(data, source, 4, [9, 9])
    assert source == old
    assert p["beats"][4]["index"] == 9 and p["beats"][4]["spoken"] == "9"
    assert p["duration"] == source["duration"] and len(p["cuts"]) == len(source["cuts"]) - 1
    with pytest.raises(ValueError):
        task.replace(data, source, 4, [8, 8])


def test_talk_swap_keeps_other_chapters_and_cards():
    data = rows(25)
    ch = []
    for j, k in enumerate(task.base.interview.TOPICS):
        ranges = [[j * 8, j * 8 + 2], [j * 8 + 4, j * 8 + 5]]
        ch.append(dict(id=k, rows=ranges, cuts=[task.interval(data, r) for r in ranges]))
    original = dict(chapters=ch, cuts=[cut for c in ch for cut in c["cuts"]], card_seconds=4, seconds=312)
    p = task.replace(data, original, 1, [6, 7])
    assert p["seconds"] == 312 and p["chapters"][1:] == ch[1:]
    assert p["cuts"][1] == [120, 160] and original["cuts"][1] == [80, 120]


def test_equal_count_does_not_mean_identical_evidence():
    a, b = [dict(hits=[k], whole=1, seconds=222) for k in ("x", "y")]
    assert review.diff(a, b)["change"] == "substitution"
    assert review.diff(a, a)["change"] == "same"


def test_probability_gap_separates_identity_from_order():
    from jev_frontiercut.story_replace_order import separate, summarize

    agrees = separate([answer(0.2, 0.7), answer(0.7, 0.2)])
    position = separate([answer(0.2, 0.7), answer(0.2, 0.7)])
    assert agrees["second"] == 0 and agrees["common"] == pytest.approx(0.5)
    assert position["common"] == 0 and position["second"] == pytest.approx(0.5)
    assert summarize([agrees, position])["flipped"] == 1
