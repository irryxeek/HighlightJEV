"""Synthetic speech verifies the context manipulation without viewing evaluation clips."""

import pytest
from jev_frontiercut import story_context as ctx
from jev_frontiercut import story_context_eval as metrics
from jev_frontiercut import story_context_plan as plan


@pytest.mark.parametrize("start,end", [(0, 6), (4, 11), (60, 66), (245, 255), (494, 500)])
def test_unchanged_local_target_and_equal_number_of_extra_words(start, end):
    words = [[i, i + 0.5, " w" + str(i)] for i in range(500)]
    out = ctx.contexts(words, start, end, 500)
    near = out["quoted"]["short"]
    actual = ctx.local.extract(words, start, end)
    assert near == actual
    for group in ("long", "distant"):
        rows = out["quoted"][group]
        assert rows["inside"] == near["inside"]
        assert rows["before"].endswith(near["before"])
        assert rows["after"].startswith(near["after"])
    true, remote = (out["extra"][k] for k in ("long", "distant"))
    assert [len(x) for x in true] == [len(x) for x in remote]
    assert not set(remote[0]).intersection(remote[1])
    assert all(not start - 60 <= i + 0.25 < end + 60 for i in remote[0] + remote[1])
    assert all(start - 60 <= i + 0.25 < start - 5 for i in true[0])
    assert all(end + 5 <= i + 0.25 < end + 60 for i in true[1])


def test_no_new_speech_no_new_request():
    item = ctx.contexts([[20, 21, " One."]], 20, 24, 90)
    assert item["quoted"]["short"] == item["quoted"]["long"] == item["quoted"]["distant"]


def test_insufficient_clean_words_cannot_draw_nearby_words():
    with pytest.raises(ValueError, match="non-overlapping"):
        ctx.contexts([[1, 2, "local"]], 10, 14, 42)


def test_near_end_without_replacement():
    words = [[i, i + 1, f" ({i})"] for i in range(400)]
    data = ctx.contexts(words, 310, 315, 400)
    assert data["extra"]["distant"] == [list(range(55)), list(range(55, 110))]


def test_count_primary_needs_center_and_both_controls():
    a = [[5, 1], [2, 1], [2, 1], [3, 0], [0, 1]]
    b = [[1, 1], [0, 0], [1, 0], [5, 1], [1, 0]]
    delta = metrics.advance(a, b)
    assert delta["wins"] == 3 and delta["qualifies"] and delta["secondary_any_loss"]
    assert not metrics.advance(a, [[1, 1], [0, 0], [1, 2], [0, 0], [0, 1]])["qualifies"]
    assert not metrics.advance(a, [[1, 1], [0, 0], [2, 1], [0, 0], [0, 1]])["qualifies"]
    with pytest.raises(ValueError):
        metrics.advance(a, b[:-1])


def test_negative_control_and_score_movement():
    p = dict(yes=0.7, no=0.2, unclear=0.1)
    q = dict(yes=0.3, no=0.4, unclear=0.3)
    r = metrics.movements([p, p, q], [q, p, p])
    assert r["total"] == 3 and r["first_old"] == r["first_new"] == 2 and r["changed"] == 2
    assert r["mad"] == pytest.approx(0.8 / 3)
    with pytest.raises(ValueError):
        metrics.movements([p], [])


def test_different_mappings_apply_to_identical_candidate_bank():
    def prob(x):
        return dict(yes=x, no=(1 - x) / 2, unclear=(1 - x) / 2)

    bank = {}
    for mode in ctx.MODES:
        for label in ("loss", "direct"):
            bank[label + "_" + mode] = dict(rows=[dict(scores=dict(keep=prob(j))) for j in [0.4, 0.8]])
        bank["manual_" + mode] = dict(
            rows=[
                dict(scores=dict(chemistry=prob(j), hall=prob(1 - j), davis=prob(j), guest=prob(0)))
                for j in [0.4, 0.8]
            ]
        )
    x = plan.channels("P05", bank)
    assert len(x) == 12
    for mode in ctx.MODES:
        assert x["flat_" + mode] == [[0, 1]] * 6
        assert x["manual_" + mode][3] == [1, 0]
        assert x["direct_" + mode] == x["loss_" + mode]


def test_equality_check_counts_card_time(monkeypatch):
    monkeypatch.setattr(ctx, "check_resource", lambda: None)
    monkeypatch.setattr(plan, "read", lambda path: dict(source=plan.digest({}), plans={}, diagnostics={}))
    monkeypatch.setattr(plan.base, "frozen", lambda code: {})
    original = dict(plan.base.BUDGET)
    with pytest.raises(KeyError):
        plan.select("P05", 329, [], {})
    assert original == plan.base.BUDGET
