import pytest
from jev_frontiercut import story_priority as job
from jev_frontiercut import story_priority_decide as decide
from jev_frontiercut import story_priority_eval as report


def test_only_candidates_approved_in_same_configuration_can_compete():
    yes = {"decision": "alternate"}
    no = {"decision": "disputed"}
    valid, pairs = job.options(
        {"a": {"1": yes, "2": yes, "3": no}, "b": {"2": yes, "3": yes}, "c": {"2": yes, "1": yes}}
    )
    assert valid["a"] == ["1", "2"]
    assert pairs == [["1", "2"], ["2", "3"]]


@pytest.mark.parametrize("names,old,role", [([], None, "none"), (["left"], "left", "sole")])
def test_no_manufactured_judgment(names, old, role):
    assert decide.winner(names, old, {}) == dict(chosen=old, reason=role)


def test_undefeated_winner_required():
    table = {("a", "b"): "a", ("a", "c"): "c", ("b", "c"): "c"}
    assert decide.winner(["b", "a", "c"], "b", table) == dict(chosen="c", reason="winner")
    table[("b", "c")] = "b"
    assert decide.winner(["c", "a", "b"], "b", table) == dict(chosen="b", reason="fallback")
    table[("b", "c")] = None
    assert decide.winner(["c", "a", "b"], "b", table) == dict(chosen="b", reason="fallback")


def test_incomplete_or_invalid_matchups_fail_closed():
    for names, old, table in [
        (["a", "b"], "a", {}),
        (["a", "b"], "c", {("a", "b"): "b"}),
        (["a", "a"], "a", {}),
        (["a", "b"], "a", {("a", "b"): "unseen"}),
    ]:
        with pytest.raises(ValueError):
            decide.winner(names, old, table)


def test_order_resolution():
    def answer(a, b):
        return {"scores": dict(first=a, second=b, abstain=1 - a - b)}

    entry = dict(
        keys=["p1", "p2"],
        results={
            "watch": [answer(0.1, 0.7), answer(0.6, 0.1)],
            "benefit": [answer(0.1, 0.7), answer(0.1, 0.6)],
        },
    )
    assert decide.compare(entry, "watch")["winner"] == "p2"
    assert decide.compare(entry, "benefit")["winner"] is None


def test_swap_only_reorders_proposals():
    obs = [
        dict(asr={"inside": f"sentence {i}"}, frames=[dict(path=f"{i}_{n}") for n in range(8)])
        for i in range(6)
    ]
    slots = [
        dict(
            base="v",
            index=i,
            goal="purpose",
            before=None,
            original=[i, i],
            alternate=[i + 1, i + 1],
            after=[i + 2, i + 2],
        )
        for i in [0, 3]
    ]
    a, b = [job.packet("neutral", obs, slots, order) for order in job.DISPLAY]
    assert len(a[1]) == 48
    assert a[1] == b[1][24:] + b[1][:24]
    slots[1]["base"] = "other"
    with pytest.raises(ValueError):
        job.packet("neutral", obs, slots, (0, 1))


def test_comparison_does_not_count_refusal_as_win():
    entries = [dict(keys=["x", "y"], winner=k) for k in ["x", "y", None]]
    marks = {"x": dict(difference=dict(delta=1)), "y": dict(difference=dict(delta=2))}
    assert [r["outcome"] for r in report.compare_gain(entries, marks)] == ["lower", "higher", "unresolved"]
    marks["x"]["difference"]["delta"] = 2
    assert all(r["outcome"] == "equal" for r in report.compare_gain(entries, marks))
