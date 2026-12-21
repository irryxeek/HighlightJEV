from copy import deepcopy

import pytest
from jev_frontiercut import p01_equal as job
from jev_frontiercut import p01_equal_eval as audit


def p(y, n, u):
    return dict(yes=y, no=n, unclear=u)


def examples():
    return [dict(start=5 * i, end=5 * i + 5) for i in range(7)]


def four():
    return dict(
        rim=p(0.72, 0.10, 0.18), made=p(0.36, 0.31, 0.33), live=p(0.5, 0.28, 0.22), edit=p(0.43, 0.28, 0.29)
    )


def test_worst_fact_becomes_four_way_tie_or_gate():
    vals = job.values(p(0.44, 0.42, 0.14), four())
    assert vals["single"] == pytest.approx(0.02)
    assert vals["last"] == pytest.approx(0.14)
    assert vals["four"] == vals["three"] == vals["dense"]
    assert vals["three"] == pytest.approx(0.03)
    assert vals["single_yes"] == 0.44 and vals["last_yes"] == 0.43
    v = job.values(p(0.44, 0.42, 0.14), {**four(), "edit": p(0.35, 0.30, 0.35)})
    assert v["four"] == 0 < v["three"]


@pytest.mark.parametrize("vec", [p(0.5, 0.25, 0.3), p(1, 0.5, -0.5), p(0, float("nan"), 0.5), {"yes": 1}])
def test_no_corrupt_answers(vec):
    with pytest.raises(ValueError):
        job.margin(vec)


def test_only_the_uncertain_made_question_can_be_overridden():
    v = {**four(), "made": p(0.1, 0.15, 0.75)}
    with pytest.raises(ValueError):
        job.values(v["edit"], v)
    val = job.values(v["edit"], v, p(0.9, 0.04, 0.06))
    assert val["four"] == pytest.approx(-0.65)
    assert val["dense"] == val["last"] == pytest.approx(0.14)
    assert val["three"] == val["four"]
    for bad in (four(), {**v, "edit": p(0.3, 0.35, 0.35)}, {**v, "made": p(0.3, 0.35, 0.35)}):
        with pytest.raises(ValueError):
            job.values(v["edit"], bad, p(0.9, 0.04, 0.06))


def test_clip_conflicts_replaced_in_time_order_with_edge_record():
    obs = examples()
    recipe, why = job.choose(obs, [1, 0.5, 0.5, 0.3, 0.9, -0.1, 0.99], 2)
    assert recipe == dict(kept=[1, 4], cuts=[[2, 11.5], [17, 26.5]], seconds=19)
    assert why == dict(priority=[4, 1], skipped={"0": "edge", "6": "edge"}, nonpositive=[])


def test_power_of_negative_entries_not_silently_promoted():
    scores = [0.25, 0.99, 0.89, -0.15, -0.25, -0.2, 1.0]
    recipe, why = job.choose(examples(), scores, 3)
    assert recipe["kept"] == [1, 3, 5]
    assert why["nonpositive"] == [3, 5]
    assert why["skipped"]["2"] == 1
    assert len(recipe["cuts"]) == 3


@pytest.mark.parametrize(
    "size,scores", [(4, [1] * 7), (0, [1] * 7), (True, [1] * 7), (2, [1] * 6), (1, [float("inf")] * 7)]
)
def test_impossible_or_invalid_is_not_reported_as_equal(size, scores):
    with pytest.raises(ValueError):
        job.choose(examples(), scores, size)


def test_time_ownership_distinguishes_added_lead_from_central_window():
    obs = examples()
    v = [0.1, 0.4, 0.6, 0.9, 0.8, 0.7, 0.2]
    rec, diag = job.choose(obs, v, 2)
    assert rec["kept"] == [3, 5]

    def at(t):
        return audit.slot(dict(action_s=t, start_s=t - 1, end_s=t + 1), obs, rec["cuts"], diag, v)

    assert at(15)["status"] == "core"
    assert at(14.95)["status"] == "margin" and at(14.95)["core"] == 2 and at(14.95)["owner"] == 3
    assert at(21.5)["status"] == "overlap" and at(21.5)["reason"] == 3
    assert at(21.5)["time_fraction"] == 0.75
    assert at(21.5)["continuous_fraction"] == 0.5
    assert at(6.5)["status"] == "rank"


def test_compare_counts_swapped_events_even_when_net_is_zero():
    rec = dict(
        plan=dict(seconds=19, kept=[1, 4]),
        scores={
            key: dict(passed=["E01"], score=1.1, metrics=dict(useful_seconds=4)) for key in audit.REFERENCES
        },
    )
    other = deepcopy(rec)
    other["plan"]["kept"] = [1, 5]
    other["scores"]["strict"].update(passed=["E03"], score=1.6)
    c = audit.summarize_pair(rec, other)
    assert c["removed"] == [4] and c["inserted"] == [5]
    assert c["changes"]["strict"] == dict(gained=["E03"], lost=["E01"], score=0.5, useful=0)
    other["plan"]["seconds"] = 18
    with pytest.raises(ValueError):
        audit.summarize_pair(rec, other)
