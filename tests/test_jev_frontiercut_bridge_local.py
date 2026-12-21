"""The post hoc nearest-candidate replay must never borrow an unobserved model judgment."""

import pytest
from jev_frontiercut import story_bridge_local as replay


def fixture():
    # A later ID need not end later in the original footage.
    return dict(
        gaps={
            "a/1": dict(base="a", pool={"3": {}, "8": {}, "1": {}}, spoken=True, short=["1", "3", "8"]),
            "a/2": dict(base="a", pool={}, spoken=True, short=[]),
            "b/1": dict(base="b", pool={"9": {}}, spoken=True, short=["9"]),
        },
        legal={"3": {"interval": [4, 6]}, "8": {"interval": [3, 4]}, "1": {"interval": [4, 6]}},
    )


def test_use_end_time_then_earliest_id():
    assert replay.closest(fixture(), "a") == {"a/1": "a/1@1"}


def test_no_inference_for_unseen_excerpt():
    doc = fixture()
    doc["gaps"]["a/1"]["short"] = ["3", "8"]
    with pytest.raises(ValueError, match="not scored"):
        replay.closest(doc, "a")


def test_silence_and_empty_selection():
    doc = fixture()
    doc["gaps"]["a/1"]["spoken"] = False
    with pytest.raises(ValueError, match="speech"):
        replay.closest(doc, "a")
    with pytest.raises(ValueError, match="valid gaps"):
        replay.closest(doc, "c")


def test_choosing_a_gap_differs_from_choosing_its_best_clip():
    def candidate(gap, option, after, gain, high):
        return dict(
            gap=gap,
            option=option,
            distance=1,
            score=dict(lift=gain, add=gain, highlight=high, shared=0, seconds=1),
            accept=dict(lift=gain > 0 and after > 0, add=gain > 0, highlight=True, shared=True),
            after=after,
        )

    scored = {
        "a@1": candidate("a", "1", 0.9, 0.9, 0.7),
        "a@2": candidate("a", "2", 0.1, 0.1, 0.8),
        "b@3": candidate("b", "3", 0.6, 0.3, 0.5),
    }
    last = {"a": "a@2", "b": "b@3"}
    r = replay.choices(dict(decisions=scored), last, "a@1")
    assert r["original_gap_latest"] == "a@2"
    assert r["nearest_lift"] == r["nearest_after"] == "b@3"
    assert r["nearest_highlight"] == "a@2"
    assert replay.choices(dict(decisions=scored), last, None)["original_gap_latest"] is None
