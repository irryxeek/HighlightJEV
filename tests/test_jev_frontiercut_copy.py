import copy

import pytest
from jev_frontiercut import story_copy as controls
from jev_frontiercut import story_copy_eval as review

YES = dict(yes=0.75, no=0.05, unclear=0.2)
NO = dict(yes=0.05, no=0.75, unclear=0.2)
MAYBE = dict(yes=0.1, no=0.1, unclear=0.8)


def material():
    return {
        k: dict(words=k, frames=[f"{k}{i}" for i in range(8)])
        for k in ("original", "alternate", "before", "after")
    }


def vote(key, left, right):
    return dict(key=key, scores=dict(copyA=left, copyB=right, uniqueA=right, uniqueB=left))


def test_deterministic_controls_do_not_depend_on_other_answers_or_insertion_order():
    slots = {str(n): dict(before="x", after="y", original=[1, 1], alternate=[n, n]) for n in range(2, 10)}
    a = controls.samples("P05", dict(slots=slots))
    assert len(set(a.values())) == 2
    b = {k: dict(s, answers=["yes"]) for k, s in reversed(list(slots.items()))}
    assert a == controls.samples("P05", dict(slots=b))
    with pytest.raises(ValueError):
        controls.samples("P05", dict(slots={"1": slots["2"], "2": slots["2"]}))


@pytest.mark.parametrize("where", ["before", "after"])
@pytest.mark.parametrize("version", ["actual", "original", "alternate"])
def test_copy_only_chosen_neighbor(where, version):
    old = material()
    changed = controls.alter(old, where, version)
    assert old == material()
    truth = review.verify(changed, old, where, version)
    assert truth == {k: "yes" if k == version else "no" for k in ("original", "alternate")}
    wrong = copy.deepcopy(changed)
    wrong["before" if where == "after" else "after"]["words"] = "wrong"
    with pytest.raises(ValueError):
        review.verify(wrong, old, where, version)


def test_duplicate_frames_with_inconsistent_speech_are_rejected():
    old = material()
    old["before"]["frames"] = old["original"]["frames"]
    with pytest.raises(ValueError):
        review.verify(old, old, "before", "actual")
    old = material()
    old["alternate"]["frames"].pop()
    with pytest.raises(ValueError):
        review.verify(old, old, "before", "actual")


def test_copy_and_unique_prefer_opposite_polarity_of_an_answer():
    for a, b, expected in [(YES, NO, "alternate"), (NO, YES, "original"), (MAYBE, MAYBE, "abstain")]:
        out = review.responses(dict(responses=[vote(0, a, b), vote(1, b, a)]))
        assert all(x["prefer"] == expected for x in out.values())
    disputed = review.responses(dict(responses=[vote(0, YES, NO), vote(1, YES, NO)]))
    for result in disputed.values():
        assert result["prefer"] == "disputed"
        assert result["labels"]["original"]["answer"] == "disputed"
    for pred in ("unclear", "disputed", "tie"):
        assert review.grade(True, pred) == review.grade(False, pred) == "unresolved"
    assert review.grade(True, "yes") == review.grade(False, "no") == "correct"
    assert review.grade(True, "no") == review.grade(False, "yes") == "incorrect"


def test_crossover_tallies_require_both_contexts():
    old = material()
    records = {}
    for v, a, b in [("actual", NO, NO), ("original", YES, NO), ("alternate", NO, YES)]:
        records[v] = dict(material=controls.alter(old, "before", v), responses=[vote(0, a, b), vote(1, b, a)])
    data = dict(proof=dict(positions=dict(before="k")), code="P05", cost={}, records=dict(before=records))
    out = review.review(data)
    assert out["switches"] == dict(copy_both=1, unique_both=1)
    assert out["grade"]["copy_positive"] == out["grade"]["clean_negative"] == dict(correct=2)
    assert out["grade"]["unique_repeated"] == dict(no=2)
    records["alternate"]["responses"] = [vote(0, MAYBE, MAYBE), vote(1, MAYBE, MAYBE)]
    out = review.review(data)
    assert out["switches"] == dict(copy_one=1, unique_one=1)
    assert out["grade"]["copy_positive"] == dict(correct=1, unresolved=1)


def test_actual_overlap_is_separate_from_exact_frame_or_transcript_reuse():
    from jev_frontiercut import story_copy_natural as actual

    a = dict(frames=list(range(8)), words="test", seconds=[0, 9], spoken=True)
    b = dict(a, seconds=[9, 18])
    assert actual.compare(a, b) == dict(
        overlap=False, any_frame=True, same_frames=True, same_nonempty_text=True, equal_input=True
    )
    assert actual.compare(a, dict(b, frames=list(reversed(b["frames"])))) == dict(
        overlap=False, any_frame=True, same_frames=False, same_nonempty_text=True, equal_input=False
    )
    blank = dict(a, words="", spoken=False)
    res = actual.compare(blank, dict(blank, seconds=[8, 10]))
    assert res["equal_input"] and res["overlap"] and not res["same_nonempty_text"]
    with pytest.raises(ValueError):
        actual.compare(a, dict(b, frames=[]))
