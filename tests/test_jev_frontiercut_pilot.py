import math

import pytest
from jev_frontiercut import p01_distance, p01_edit, p05_edit, p08_edit, pilot


@pytest.mark.parametrize("module", [p01_edit, p05_edit, p08_edit])
def test_all_answer_positions_receive_one_vote(module):
    spec = module.questions()
    qs = pilot.tasks(spec)
    assert len(qs) == 3 * len(spec)
    for k in spec:
        assert {next(iter(qs[k + str(i)]["criteria"])) for i in range(3)} == {"yes", "no", "unclear"}
    fake = {
        k: dict(probabilities={name: float(i == 0) for i, name in enumerate(q["criteria"])})
        for k, q in qs.items()
    }
    assert all(set(scores.values()) == {1 / 3} for scores in pilot.combine(fake, spec).values())
    fake[next(iter(fake))]["probabilities"]["no"] = math.nan
    with pytest.raises(ValueError):
        pilot.combine(fake, spec)


def test_full_court_coverage_and_no_repeat():
    windows = p01_edit.candidates([], 3630)
    assert len(windows) == 726
    assert windows[0] == (0.0, 5.0) and windows[-1] == (3625.0, 3630.0)
    positive = {"yes": 0.8, "no": 0.1, "unclear": 0.1}
    negative = {"no": 0.8, "yes": 0.1, "unclear": 0.1}
    rows = [dict(start=a, end=b, scores={k: positive for k in p01_edit.questions()}) for a, b in windows[:6]]
    for i, k in enumerate(("live", "made", "edit", "rim")):
        rows[i]["scores"][k] = negative
    assert p01_edit.pick(rows)["cuts"] == [[17.0, 30.0]]
    with pytest.raises(ValueError):
        p01_edit.pick(rows[:1] + rows[-1:])


def test_release_check_requires_a_unique_winner():
    assert p01_distance.decide(dict(yes=0.4, no=0.4, unclear=0.2)) == "unclear"
    assert p01_distance.decide(dict(yes=0.2, no=0.4, unclear=0.4)) == "unclear"
    assert p01_distance.decide(dict(yes=0.2, no=0.6, unclear=0.2)) == "far"
    assert p01_distance.decide(dict(yes=0.6, no=0.2, unclear=0.2)) == "near"


def test_release_check_keeps_abstentions_and_rebuilds_overlaps():
    p = dict(yes=0.8, no=0.1, unclear=0.1)
    rows = [
        dict(start=a, end=b, scores={k: p for k in p01_edit.questions()})
        for a, b in p01_edit.candidates([], 15)
    ]
    labels = {0: "near", 1: "near", 2: "unclear"}
    assert p01_distance.filter_plan(rows, labels)["cuts"] == p01_edit.pick(rows)["cuts"]
    labels[1] = "far"
    plan = p01_distance.filter_plan(rows, labels)
    assert plan == {"cuts": [[0, 6.5], [7, 15]], "seconds": 14.5}
    for incomplete in ({0: "near"}, {**labels, 1: "yes"}, {**labels, 4: "near"}):
        with pytest.raises(ValueError):
            p01_distance.filter_plan(rows, incomplete)
    assert not p01_edit.keep(dict(rows[-1]["scores"], live={"yes": 0.5, "unclear": 0.5, "no": 0.0}))


def test_coda_never_replaces_ending_or_overflows():
    from jev_frontiercut.p08_coda import extend

    plan = dict(cuts=[[0, 270]], review_needed=[])
    scores = {"story": {"yes": 0.82}, "ending": {"yes": 0.75}}
    assert extend(plan, [dict(start=268, end=282, scores=scores)]) is None
    assert extend(plan, [dict(start=280, end=311, scores=scores)]) is None
    assert extend(plan, [dict(start=280, end=310, scores=scores)])["duration"] == 300
    assert extend(plan, [dict(start=280, end=310, scores={**scores, "story": {"yes": 0.3}})]) is None


def test_review_rejects_non_widescreen_and_respects_explicit_metadata():
    from jev_frontiercut.pilot_review import widescreen

    assert widescreen(dict(width=640, height=360))
    assert not widescreen(dict(width=640, height=480))
    assert not widescreen(dict(width=640, height=360, display_aspect_ratio="4:3"))
    assert not widescreen(dict(width=640, height=360, sample_aspect_ratio="3:2"))


def test_cards_count_in_seek_time():
    from jev_frontiercut.pilot_review import timeline

    plan = {"chapters": [{"title": "chapter", "cuts": [[1, 10], [12, 15]]}], "card_seconds": 4}
    assert [p["t"] for p in timeline(dict(plan=plan, duration=16))] == [0, 4, 13]
    with pytest.raises(ValueError):
        timeline(dict(plan=plan, duration=12))
