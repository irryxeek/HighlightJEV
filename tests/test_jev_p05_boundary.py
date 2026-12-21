from copy import deepcopy

import pytest
from jev_frontiercut import p05_boundary as edit


def row(a, b, guest=True):
    return dict(
        start=a,
        end=b,
        scores={"guest": {"yes": 0.9 if guest else 0.05, "no": 0.08, "unclear": 0.02 if guest else 0.87}},
    )


def words():
    return [
        (1, 2, "Other."),
        (3, 3.5, "I"),
        (3.5, 3.8, "chose"),
        (3.8, 4.5, "chemistry."),
        (5.5, 6, "It's"),
        (6, 7, "a"),
        (7, 7.8, "science."),
        (8, 9, "19."),
        (9.5, 10, "and"),
        (10, 10.2, "early"),
        (10.2, 10.6, "80s"),
        (10.6, 11.7, "ideas."),
        (11.9, 12.3, "Yet"),
    ]


def test_one_sentence_only():
    assert edit.lead(words(), row(0, 5), row(5, 9.2), "Why chemistry?") == [2.88, 5]
    assert edit.tail(words(), row(5, 9.2), row(9.3, 14)) == 11.8


def test_no_unsupported_antecedent_or_guest_change():
    assert edit.lead(words(), row(0, 5), row(5, 9.2), "Where did you meet?") is None
    assert edit.lead(words(), row(0, 5, False), row(5, 9.2), "Why chemistry?") is None
    assert edit.tail(words(), row(5, 9.2), row(9.3, 14, False)) is None


@pytest.mark.parametrize("new", ["1980.", "19", "3.14", "19?"])
def test_no_unrelated_extensions(new):
    w = words()
    w[7] = (8, 9, new)
    if new == "1980.":
        w[8] = (9.5, 10, "I")
    assert edit.tail(w, row(5, 9.2), row(9.3, 14)) is None


def test_no_gap_between_turns_and_no_question():
    w = words()
    w[3] = (3.8, 4.5, "chemistry?")
    assert edit.lead(w, row(0, 5), row(5, 9.2), "Why chemistry?") is None
    w = words()
    w[8] = (10.1, 10.2, "and")
    assert edit.tail(w, row(5, 9.2), row(9.3, 14)) is None


def test_preserve_originals_and_time_budget():
    rows = [row(0, 5), row(5, 9.2), row(9.3, 14), row(20, 320)]
    plan = dict(
        chapters=[dict(id="a", title="Why chemistry?", cuts=[[5, 9.2], [20, 320]], rows=[[1, 1], [3, 3]])],
        cuts=[[5, 9.2], [20, 320]],
        seconds=308.2,
        card_seconds=4,
    )
    original = deepcopy(plan)
    new, changes = edit.repair(plan, rows, words())
    assert original == plan
    assert [x["kind"] for x in changes] == ["antecedent", "decade"]
    assert new["cuts"] == [[2.88, 5], [5, 11.8], [20, 320]]
    assert new["seconds"] == 312.92
    plan["chapters"][0]["cuts"][-1][1] = 371
    plan["cuts"][-1][1] = 371
    plan["seconds"] = 359.2
    rows[-1]["end"] = 371
    assert edit.repair(plan, rows, words()) == (plan, [])
