"""P01 post-selection, matched time shifts and private inspection tools."""

import pytest
from jev_frontiercut import p01_cycle as cycle
from jev_frontiercut import p01_shift as shift
from jev_frontiercut import p01_shift_eval as report
from jev_frontiercut import p01_watch as watch


def test_locate_abstains_on_ties_or_impossible_order():
    scores = dict.fromkeys(shift.OPTIONS, 0.0)
    scores.update(A=0.5, B=0.5)
    assert shift.locate(scores) == "unclear"
    for pair in [("E", "D"), ("unclear", "B"), ("A", "unclear")]:
        assert shift.actions(*pair) == ["unclear", "unclear"]
    assert shift.actions("C", "E") == ["trim", "keep"]
    assert shift.actions("A", "C") == ["keep", "trim"]
    assert shift.actions("C", "C") == ["trim", "trim"]
    with pytest.raises(ValueError):
        shift.locate({**scores, "A": 0.4})


def test_six_rotations_each_question_support_same_label():
    answers = {}
    for side, winner in (("head", "A"), ("tail", "D")):
        for i in range(6):
            answers[side + str(i)] = {"probabilities": {k: float(k == winner) for k in shift.OPTIONS}}
    out = shift.summarize("locate", answers)
    assert out["blocks"] == ["A", "D"] and out["instruction"] == ["keep", "trim"]
    assert len(shift.locate_questions()) == 12


def event(tag, start, action, end):
    return dict(id=tag, start_s=start, action_s=action, end_s=end)


def test_cut_boundary_keeps_endpoint_with_preceding_block():
    span = (10, 20)
    assert report.block(span, 11.5) == "B"
    assert report.block(span, 11.5, endpoint=True) == "A"
    assert report.block(span, 20) is None
    assert report.block(span, 20, endpoint=True) == "E"
    assert report.block(span, 9) is None
    with pytest.raises(ValueError):
        report.boundaries((1, 7))


def test_no_ambiguous_basket_and_no_false_free_edge():
    current = event("a", 12, 15, 17)
    nearby = event("b", 8, 9, 10.5)
    other = event("c", 18, 19, 21)
    assert report.evidence((10, 20), [current, other]) is None
    assert report.evidence((10, 20), [nearby]) is None
    x = report.evidence((10, 20), [current, nearby])
    assert x["sides"] == {"tail": "clear"}
    assert report.evidence((10, 20), [other])["sides"] == {"tail": "critical"}
    assert report.evidence((10, 20), [event("a", 9, 11, 13)])["sides"] == {"head": "critical"}


def test_matched_shifts_equal_weight_events_only_after_pairing():
    def make(tag, parent, status, decision, side="head"):
        return dict(event=tag, parent=parent, status=status, side=side, **dict.fromkeys(shift.ARMS, decision))

    rows = []
    for i in (1, 2):
        rows.extend([make("a", i, "critical", "trim")] * 3 + [make("a", i, "clear", "trim")])
    rows.extend(
        [
            make("b", 3, "critical", "unclear"),
            make("b", 3, "clear", "trim"),
            make("c", 4, "critical", "trim"),
            make("c", 4, "clear", "trim", "tail"),
        ]
    )
    result = report.paired(rows)
    assert result["n_events"] == 2 and result["n_pairs"] == 3
    assert result["critical_without_control"] == [["c", 4, "head"]]
    assert result["means"]["locate"] == {"critical": 0.5, "clear": 1.0}
    assert report.paired([])["means"]["trim"]["critical"] is None


def test_rotate_changes_only_the_assignment_of_pairs_and_preserves_budget():
    cuts = [[0, 10], [12, 22], [26, 36]]
    before = [[1.5, 10], [12, 20.5], [27.5, 34.5]]
    rows = list(cycle.rotations(cuts, before))
    assert rows == [before, [[0, 8.5], [13.5, 20.5], [27.5, 36]], [[1.5, 8.5], [13.5, 22], [26, 34.5]]]
    assert all(sum(y - x for x, y in row) == 24 for row in rows)
    assert cycle.stats(4, [1, 4, 6])["tie"] == 1
    with pytest.raises(ValueError):
        list(cycle.rotations([[0, 10]], [[0, 9]]))
    with pytest.raises(ValueError):
        list(cycle.rotations(cuts, before[:2]))


def test_separate_movie_times_from_source_times_and_return_absent_probes():
    spans = watch.timeline([[0, 4], [11.5, 15], [20, 22]])
    assert watch.point(spans, 0) == 0
    assert watch.point(spans, 4) is None
    assert watch.point(spans, 11.5) == 4
    assert watch.point(spans, 15) is None
    assert watch.point(spans, 21.125) == 8.625
    assert watch.sections(spans, 11, 20) == [dict(src=[11.5, 15], out=[4, 7.5])]
    assert watch.probes(dict(a=9, center=10, b=10.2)) == [9.25, 10, 10.1]
    with pytest.raises(ValueError):
        watch.timeline([[6, 6]])


def test_only_original_position_can_be_shown(monkeypatch):
    monkeypatch.setattr(watch, "read", lambda _: {"slots": {"sample": ["k"]}})
    row = dict(span=[1, 9], instruction=["trim", "keep"], shift=0, probabilities={})
    archive = {"locate": {"k": [dict(row, shift=-1.5), row]}}
    answers = watch.original_answers("sample", archive, [[1, 9]], [[2.5, 9]], "locate")
    assert answers[0]["actions"] == ["trim", "keep"]
    with pytest.raises(ValueError):
        watch.original_answers("sample", archive, [[1, 9]], [[1, 7.5]], "locate")
    with pytest.raises(ValueError):
        shift.zero([row, row])


def shifted(dt, head, tail):
    return dict(span=[10 + dt, 20 + dt], shift=dt, blocks=[head, tail], instruction=shift.actions(head, tail))


@pytest.mark.parametrize(("side", "step", "blocks"), [(0, -1.5, ("B", "E")), (1, 1.5, ("A", "D"))])
def test_second_view_must_check_the_same_physical_interval(side, step, blocks):
    from jev_frontiercut.p01_aligned import confirm

    src = shifted(0, "C", "C")
    alt = shifted(step, *blocks)
    assert confirm(src, alt, side, "relative")
    assert not confirm(src, alt, side, "aligned")
    assert confirm(src, shifted(step, "C", "C"), side, "aligned")
    assert not confirm(src, shifted(step, "D", "B"), side, "aligned")
    assert not confirm(src, shifted(step, "C", "unclear"), side, "aligned")
    assert not confirm(shifted(0, "A", "E"), shifted(step, "C", "C"), side, "relative")
    with pytest.raises(ValueError):
        confirm(src, shifted(-step, "C", "C"), side, "relative")
