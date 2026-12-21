import pytest
from jev_frontiercut import story_delta_stability as stability
from jev_frontiercut import story_tradeoff as trade
from jev_frontiercut import story_tradeoff_eval as evaluate


def answer(y):
    return dict(yes=y, no=1 - y, unclear=0.0)


def ballot(y):
    return dict(probabilities=answer(y))


def test_omitted_rotation():
    x = {side + str(i): ballot(v) for side in ("A", "B") for i, v in enumerate([0, 0.5, 1])}
    assert stability.group(x, None)["A"]["yes"] == 0.5
    assert stability.group(x, 0)["B"]["yes"] == 0.75
    assert stability.group(x, 2)["A"]["yes"] == 0.25
    with pytest.raises(ValueError):
        stability.group(x, 3)


def test_aligned_control_uses_same_side_and_same_material():
    raw = {
        "records": {
            "k": {
                "real": {
                    "support": [
                        dict(key="one", scores=dict(A=answer(0.8), B=answer(0.1))),
                        dict(key="two", scores=dict(B=answer(0.2), A=answer(0.7))),
                    ]
                },
                "duplicate": {
                    "support": [
                        dict(scores=dict(A=answer(0.8), B=answer(0.2))),
                        dict(scores=dict(A=answer(0.7), B=answer(0.1))),
                    ]
                },
            }
        },
        "costs": {"real": dict(support={"calls": 2})},
    }
    r = stability.transitions(raw, "support")
    assert r["mean_abs"] == 0 and r["labels"] == {"yes_yes": 2, "no_no": 2}


def test_non_symmetric_orders_align_incoming_and_outgoing():
    pair = [
        dict(key="k", scores=dict(A=answer(0.3), B=answer(0.9))),
        dict(key="v", scores=dict(A=answer(0.4), B=answer(0.7))),
    ]
    outcome = trade.scores(pair)
    assert outcome == pytest.approx(dict(add=0.4, drop=0.3, both=0.3, gap=-0.6))
    assert trade.scores(pair[::-1]) == pytest.approx(dict(add=0.3, drop=0.1, both=0.1, gap=-1.2))


def test_authorized_range_and_exact_ties():
    assert trade.best(["x", "b"], dict(x=0.7, b=0.7, z=1), "b") == dict(chosen="b", tied=True, previous="b")
    assert trade.best(["x", "b"], dict(x=-0.8, b=-0.7, z=1), "x")["chosen"] == "b"
    for pool in [["x", "x"], [], ["z"]]:
        with pytest.raises(ValueError):
            trade.best(pool, dict(x=0.1, z=0.5), "x")


def test_never_compare_changes_for_distinct_edits():
    slots = {k: dict(base=k[0]) for k in ["a0", "a1", "b0"]}
    assert trade.sequence(slots, slots) == [["a0", "a1"]]
    available = {"a0": dict(difference=dict(delta=1)), "a1": dict(difference=dict(delta=-1))}
    out = evaluate.outcomes(evaluate.winners(dict(a0=0, a1=0), [["a0", "a1"]]), available)
    assert out["outcomes"] == {"unresolved": 1}


def test_remaining_pairs_drop_ties_and_equivalent_reversals():
    from jev_frontiercut import story_tradeoff_check as replay

    first = dict(keys=["a/0", "a/1"], winner="a/1", outcome="higher", deltas=[0, 1])
    back = dict(keys=["a/1", "a/0"], winner="a/1", outcome="higher", deltas=[1, 0])
    tied = dict(keys=["a/2", "a/0"], winner="a/0", outcome="equal", deltas=[1, 1])
    last = dict(keys=["a/1", "a/2"], winner="a/2", outcome="lower", deltas=[1, 0])
    rec = dict(duels=dict(comparisons=[first]), universe=dict(comparisons=[back, tied, last]))
    result = replay.rows(rec)
    assert len(result["duels"]) == 1
    assert result["other"] == {("a/1", "a/2"): ((1, 0), False)}
    rec["universe"]["comparisons"].append(first)
    with pytest.raises(ValueError):
        replay.rows(rec)


def test_paired_comparisons_are_oriented_and_require_same_reference():
    from jev_frontiercut import story_tradeoff_check as replay

    a = {("a/1", "a/2"): ((0, 1), True)}
    b = {("a/1", "a/2"): ((0, 1), False)}
    assert replay.paired(a, b)["counts"] == {"improve": 1}
    assert replay.paired(b, a)["counts"] == {"lose": 1}
    with pytest.raises(ValueError):
        replay.paired(a, {("a/1", "a/2"): ((1, 0), False)})
