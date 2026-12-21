"""Exercise link assignment, request isolation, feasibility and crossovers on synthetic inputs."""

import json

import pytest
from jev_frontiercut import story_link as trial
from jev_frontiercut import story_link_attribution as attribution
from jev_frontiercut import story_link_eval as evaluation
from jev_frontiercut import story_link_plan as policy

YES = dict(yes=0.7, no=0.2, unclear=0.1)
NO = dict(yes=0.2, no=0.7, unclear=0.1)
TIE = dict(yes=0.4, no=0.4, unclear=0.2)


def pair(a, b, hit):
    return dict(a=a, b=b, scores=dict(thread=YES, response=NO, together=YES if hit else TIE))


@pytest.mark.parametrize("n", [5, 6, 95, 186])
def test_permutation_holds_b_fixed_and_round_trips(n):
    base = trial.layout(n, "near")
    alt = trial.layout(n, "far")
    assert json.loads(json.dumps(base)) == base
    assert [b for a, b in base] == [b for a, b in alt] == list(range(1, n))
    assert sorted(a for a, b in alt) == list(range(n - 1))
    assert all(a != b and a != b - 1 for a, b in alt)


def test_pair_contains_no_external_dialogue_position_or_answer():
    def clip(key):
        return dict(
            start=219.6,
            end=244,
            frames=[dict(path=f"{key}{j}", time=222.13) for j in range(8)],
            asr=dict(inside=key, before="leak", after="leak"),
            scores=dict(thread=YES),
        )

    a, b = clip("first"), clip("second")
    state, frames = trial.pair_state(a, b, "Make a short edit")
    text = json.dumps(state)
    assert len(frames) == 16 and frames == a["frames"] + b["frames"]
    assert all(word not in text for word in ("leak", "219.6", "222.13", "thread"))
    assert text.index("first") < text.index("second")
    with pytest.raises(ValueError):
        trial.pair_state(a, dict(b, frames=[]), "test")


def test_only_real_edges_enter_gate_and_ties_refuse():
    rows = [pair(i, j, i == 0) for i, j in trial.layout(6, "near")]
    alt = [pair(i, j, False) for i, j in trial.layout(6, "far")]
    switches = policy.switches(rows, 6)
    assert switches["real"] == [False, True, False, False, False, False]
    assert switches["rotate"] == [False, False, False, False, True, False]
    assert evaluation.joint(rows, alt)["gate"] == dict(near=1, far=0, near_only=1, far_only=0)
    with pytest.raises(ValueError):
        policy.switches(alt, 6)
    with pytest.raises(ValueError):
        evaluation.joint(rows, rows)


def example(n=18):
    return [
        dict(
            start=i * 20,
            end=i * 20 + 20,
            asr=dict(inside=str(i)),
            scores={**dict.fromkeys(trial.VISIBLE, YES), "story": YES, "playable": YES},
        )
        for i in range(n)
    ]


def test_film_picker_reproduces_original_when_open_slot_is_not_needed():
    rows = example()
    old = policy.film.pick(rows)
    assert (
        old
        == policy.movie(rows, "fixed", [True] * len(rows))
        == policy.movie(rows, "open", [True] * len(rows))
    )
    assert len(old["beats"]) == 11


def test_unsupported_slot_is_neutral_only_if_both_checks_pass():
    row = example()[0]
    row["scores"]["choice"] = TIE
    row["scores"]["conflict"] = NO
    assert policy.role_for(row, ("choice", "conflict"), "open") == ("supplement", 0.0)
    assert policy.role_for(row, ("choice", "conflict"), "fixed") == ("choice", 0.0)
    row["scores"]["playable"] = TIE
    assert policy.role_for(row, ("choice", "conflict"), "open") is None
    assert policy.role_for(row, ("identity", "conflict"), "open") == ("identity", pytest.approx(0.5))


def test_impossible_role_plan_cannot_fall_back_to_shorter_arc():
    rows = example()
    for i, r in enumerate(rows):
        r["scores"].update(conflict=NO, choice=NO, consequence=NO, ending=NO, playable=YES if i < 6 else NO)
    assert len(attribution.impossible_slots(rows)["empty"]) == 8
    assert attribution.impossible_slots(rows)["certified_impossible"]
    assert policy.movie(rows, "open", [True] * len(rows)) is None
    assert policy.movie(rows, "fixed", [True] * len(rows)) is not None
    assert evaluation.comparison(dict(plan=None), dict(plan=None)) is None


def test_interview_edges_are_within_chapter_only():
    a = dict(
        cuts=[[0, 1], [1, 2]],
        card_seconds=4,
        chapters=[
            dict(id="x", title="A", rows=[[0, 3], [4, 5]], cuts=[[0, 1]]),
            dict(id="y", title="B", rows=[[6, 8], [11, 12]], cuts=[[1, 2]]),
        ],
    )
    assert evaluation.used("P05", a) == [4]
    assert policy.physical(a) != policy.physical(dict(a, card_seconds=3))
    assert policy.physical(a) == policy.physical(dict(a, source_label="new"))


def test_render_manifest_includes_only_predeclared_branches():
    for code, n in (("P08", 3), ("P05", 4)):
        assert sum(policy.publish(code, m, k) for m in policy.MODES[code] for k in policy.RULES) == n
        assert not any(policy.publish(code, m, "rotate") for m in policy.MODES[code])


@pytest.mark.parametrize("n", [0, 3, 4])
def test_reject_too_few_candidates_for_shifted_pairs(n):
    with pytest.raises(ValueError):
        trial.layout(n, "far")
