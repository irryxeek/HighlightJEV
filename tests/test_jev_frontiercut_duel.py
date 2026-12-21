import pytest
from jev_frontiercut import story_duel as duel
from jev_frontiercut import story_duel_eval as audit
from jev_frontiercut import story_duel_select as pick

x = [1, 2, 3, 4, 5, 6]
y = [1, 2, 3, 4, 7, 8]


def record(p, q):
    return {
        name: dict(p=dict(first=probs[0], second=probs[1], abstain=probs[2]))
        for name, probs in zip(duel.VIEWS, (p, q), strict=True)
    }


def test_symmetry_and_identical_chapter():
    assert duel.proposal(x, y, 2) == duel.proposal(y, x, 2)
    assert duel.proposal(x, y, 0) == (None, None)
    with pytest.raises(ValueError):
        duel.proposal(x, y, -1)


@pytest.mark.parametrize(
    "p,q,status,vote,margin",
    [
        ((0.7, 0.2, 0.1), (0.1, 0.8, 0.1), "prefer_A", 1, 0.6),
        ((0.2, 0.7, 0.1), (0.8, 0.1, 0.1), "prefer_B", -1, -0.6),
        ((0.7, 0.2, 0.1), (0.7, 0.2, 0.1), "position_first", 0, 0),
        ((0.1, 0.6, 0.3), (0.3, 0.6, 0.1), "position_second", 0, -0.1),
        ((0.1, 0.1, 0.8), (0.4, 0.5, 0.1), "abstain", 0, 0.05),
        ((0.45, 0.45, 0.1), (0.1, 0.8, 0.1), "abstain", 0, 0.35),
    ],
)
def test_restore_identity(p, q, status, vote, margin):
    r = pick.compare(record(p, q))
    assert r["status"] == status
    assert r["scores"]["agreement"] == vote
    assert r["scores"]["both"] == pytest.approx(margin)
    assert pick.compare(record(q, p))["scores"]["both"] == pytest.approx(-margin)


def test_no_partial_or_invalid_probability_votes():
    with pytest.raises(ValueError):
        pick.compare({})
    for p in [(1, 1, 0), (1.1, 0, -0.1), (float("nan"), 0, 0)]:
        with pytest.raises(ValueError):
            pick.compare(record(p, (0.1, 0.1, 0.8)))


def test_every_same_chapter_counts_as_zero_no_reweighting():
    k, p = duel.proposal(x, y, 2)
    rows = {k: pick.compare(record((0.7, 0.2, 0.1), (0.1, 0.8, 0.1)))}
    menus = {"y": dict(ids=y), "x": dict(ids=x)}
    vote = pick.tournament(menus, rows)
    win = "x" if p["A"] == x[4:] else "y"
    assert set(vote["choices"].values()) == {win}
    assert vote["scores"]["both"][win]["mean"] == pytest.approx(0.2)
    assert vote == pick.tournament(dict(reversed(list(menus.items()))), rows)
    assert vote["used"] == [k]
    with pytest.raises(ValueError):
        pick.tournament({"a": dict(ids=x), "b": dict(ids=x)}, rows)


def test_no_decision_and_equal_reference_are_separate():
    margins = {m: 0 for m in audit.ALL}
    margins.update(single=1, both=-1)
    assert set(audit.paired([1, 1], margins).values()) == {"equal"}
    result = audit.paired([1, 2], margins)
    assert result["single"] == "wrong" and result["both"] == "right" and result["agreement"] == "tied"
    with pytest.raises(ValueError):
        audit.paired([2, 1], {"both": 0.02})
