import copy

import pytest
from jev_frontiercut import story_delta as job
from jev_frontiercut import story_delta_decide as make
from jev_frontiercut import story_delta_eval as ev

YES = dict(yes=0.8, no=0.1, unclear=0.1)
NO = dict(no=0.8, yes=0.1, unclear=0.1)
UNK = dict(yes=0.2, no=0.1, unclear=0.7)


def row(key, left, right):
    return dict(key=key, scores=dict(A=left.copy(), B=right.copy()))


def test_identity_checks_use_both_excerpts_without_changing_inputs():
    slot = dict(original=[1, 1], alternate=[2, 2], before=[0, 0], after=[3, 3])
    stable = copy.deepcopy(slot)
    variants = list(job.variants(slot))
    assert slot == stable
    assert [v[2] for v in variants[:2]] == list(job.ask.ORDERS)
    for (_, item, _), source in zip(variants[2:], ("original", "alternate"), strict=True):
        assert item["original"] == item["alternate"] == slot[source]
        assert item["before"] == slot["before"] and item["after"] == slot["after"]


def test_balanced():
    for kind in job.STEMS:
        questions = job.pilot.tasks(job.spec(kind))
        assert list(questions) == ["A0", "B0", "A1", "B1", "A2", "B2"]
        for letter in job.SIDES:
            for label in job.ANSWERS:
                assert sorted(
                    list(v["criteria"]).index(label) for k, v in questions.items() if k.startswith(letter)
                ) == [0, 1, 2]


@pytest.mark.parametrize("safe", [False, True])
def test_align_with_actual_material_and_reject_position_preference(safe):
    win = [row(1, NO, YES), row(2, YES, NO)]
    assert make.verdict(win, safe)["decision"] == "alternate"
    assert make.verdict(win[::-1], safe)["decision"] == "original"
    assert make.verdict([win[0], row(2, NO, YES)], safe)["decision"] == "disputed"
    assert make.verdict([row(1, YES, YES), row(2, YES, YES)], safe)["decision"] == "abstain"
    assert make.verdict(win, safe)["margin"] == pytest.approx(1.4)
    with pytest.raises(ValueError):
        make.verdict(win[:1], safe)
    with pytest.raises(ValueError):
        make.verdict([win[0], win[0]], safe)


def test_safe_change_needs_both_sides():
    for a, b in [(UNK, YES), (NO, UNK), (dict(yes=0.45, no=0.45, unclear=0.1), YES)]:
        pair = [row(1, a, b), row(2, b, a)]
        assert make.verdict(pair, False)["decision"] == "alternate"
        assert make.verdict(pair, True)["decision"] == "abstain"


@pytest.mark.parametrize(
    "bad",
    [
        dict(yes=1, no=0),
        dict(yes=1, no=0.5, unclear=0.2),
        dict(yes=-1, no=1, unclear=1),
        dict(yes=float("nan"), no=0.5, unclear=0.5),
    ],
)
def test_fail_closed(bad):
    with pytest.raises(ValueError):
        make.verdict([row(1, bad, NO), row(2, NO, YES)], False)


def test_distinct_null_check_strings():
    assert ev.null_class(row(1, NO, NO)) == "both_no"
    assert ev.null_class(row(1, YES, YES)) == "both_yes"
    assert ev.null_class(row(1, YES, UNK)) == "one_yes"
    assert ev.null_class(row(1, UNK, NO)) == "unresolved"
    x = dict(duplicate=dict(unique=[row(1, NO, NO), row(2, YES, NO)]))
    y = copy.deepcopy(x)
    assert ev.duplicate_stats(dict(x=x, y=y), "unique")["counts"] == dict(both_no=1, one_yes=1)
    y["duplicate"]["unique"][0]["scores"]["A"] = YES
    with pytest.raises(ValueError):
        ev.duplicate_stats(dict(x=x, y=y), "unique")


def test_effect_direction_and_no_collapsing_missing_edits():
    d = make.verdict([row(1, NO, YES), row(2, YES, NO)], False)
    available = dict(k=dict(difference=dict(lost=[], gained=["second"])))
    out = ev.directional_stats(dict(k=d), available)
    assert out["original"] == dict(other={"no": 1}, observed={})
    assert out["alternate"] == dict(observed={"yes": 1}, other={})
