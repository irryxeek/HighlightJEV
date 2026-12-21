import json

import pytest
from jev_frontiercut import brief_filter as bf
from jev_frontiercut.brief_parse import OPTIONS, STEM, SYSTEM, messages, parse
from jev_frontiercut.brief_run import compile_spec
from jev_frontiercut.brief_salience import expectation


def sample():
    return dict(
        goal="Collect useful answers.",
        duration_quote="5 minutes",
        exclude="",
        mode="topics",
        checks=dict(loss="Needed.", topics=["Topic 1.", "Topic 2."], speaker="Guest alone."),
    )


def test_text_only_and_order():
    request = "Make a clip of 5 minutes."
    assert messages(request) == [dict(role="system", content=SYSTEM), dict(role="user", content=request)]
    actual = parse(json.dumps(sample()), request)
    goal, qs = compile_spec(actual, ["guest", "one", "two", "essential"])
    assert goal == sample()["goal"]
    assert [q[0].removeprefix(STEM) for q in qs.values()] == [
        "Guest alone.",
        "Topic 1.",
        "Topic 2.",
        "Needed.",
    ]
    assert all(opts == OPTIONS for _, opts in qs.values())
    with pytest.raises(ValueError):
        compile_spec(actual, ["guest", "one", "essential"])


@pytest.mark.parametrize(
    "fields",
    [
        dict(checks={"speaker": "A."}),
        dict(duration_quote="16–60 s"),
        dict(mode="unexpected"),
        dict(cuts=[]),
        dict(exclude=None),
    ],
)
def test_malformed_response_rejected(fields):
    with pytest.raises(ValueError):
        parse(json.dumps({**sample(), **fields}), "Make a clip of 5 minutes.")


def test_half_budget_and_expectation():
    assert bf.nominations([0.2, 0.2, 0.5, 0.9, 0.1]) == {
        "all": [0, 1, 2, 3, 4],
        "generic": [0, 2, 3],
        "uniform": [0, 2, 4],
    }
    example = {"probabilities": {str(i): 1 / 6 for i in range(6)}, "score": 2.5}
    assert expectation(example) == pytest.approx(0.5)
    with pytest.raises(ValueError):
        expectation(dict(example, score=2.2))


def test_filter_preserves_source_times():
    yes = {"yes": 1.0, "no": 0.0, "unclear": 0.0}
    rows = [
        dict(start=5 * i, end=5 * i + 5, scores={k: yes for k in ["rim", "made", "live", "edit"]})
        for i in range(4)
    ]
    assert bf.select("P01", rows, {2})["cuts"] == [[7, 16.5]]
    assert bf.select("P01", rows, {0, 1, 2, 3})["chosen"] == [0, 1, 2, 3]
