import json

import pytest
from jev_frontiercut import p08_edit as edit


def test_full_film_covered_even_with_overlapping_tokens_and_silence():
    words = [(20, 28, "hello."), (21, 25, "there!"), (48, 49, "and"), (52, 57, "today.")]
    for duration in (2700.0, 4465.027233, 5400.0):
        cuts = edit.candidates(words, duration)
        assert cuts[0][0] == 0 and cuts[-1][1] == duration
        assert len(cuts) <= 220
        assert all(a < b for a, b in cuts)
        assert all(a[1] == b[0] for a, b in zip(cuts, cuts[1:], strict=False))
        assert not any(x < t < y for x, y, _ in words for t, _ in cuts)
    assert edit.candidates([], 240) == [(i * 24, (i + 1) * 24) for i in range(10)]
    with pytest.raises(ValueError):
        edit.candidates([(3, 2, "bad")], 2700)


def test_choices_and_required_roles():
    questions = edit.questions()
    assert {"goal", "conflict", "choice", "consequence", "ending"} <= questions.keys()
    for prompt, answers in questions.values():
        assert prompt and set(answers) == {"yes", "no", "unclear"}


def rows(duration):
    return [
        dict(
            start=a,
            end=b,
            asr=dict(inside=f"Line {i}"),
            scores={k: dict(yes=0.7, no=0.2, unclear=0.1) for k in edit.questions()},
        )
        for i, (a, b) in enumerate(edit.candidates([], duration))
    ]


def test_summary_prioritizes_ending_excludes_credits_and_flags_uncertainty():
    data = rows(2700)
    for r in data:
        r["scores"]["goal"] = dict(yes=0.1, no=0.1, unclear=0.8)
        r["scores"]["ending"] = dict(yes=0.05, no=0.9, unclear=0.05)
    for r in data[-3:]:
        r["scores"]["ending"] = dict(yes=0.95, no=0.01, unclear=0.04)
    for r in data[-2:]:
        r["scores"]["story"] = dict(yes=0.05, no=0.9, unclear=0.05)
    result = edit.pick(data)
    assert result["cuts"][-1][1] == data[-3]["end"]
    assert result["beats"][-1]["role"] == "ending"
    assert result["review_needed"] == [result["beats"][1]["index"]]
    assert all(a[1] < b[0] for a, b in zip(result["cuts"], result["cuts"][1:], strict=False))
    assert 180 <= result["duration"] <= 300
    assert json.loads(json.dumps(result)) == result


def test_merge_adjacent_beats_and_reject_invalid_inputs():
    assert edit.pick(rows(240))["cuts"] == [[0, 240]]
    with pytest.raises(ValueError):
        edit.pick(rows(150))
    with pytest.raises(ValueError):
        edit.pick(rows(240)[::-1])
    with pytest.raises(ValueError):
        edit.pick([])
