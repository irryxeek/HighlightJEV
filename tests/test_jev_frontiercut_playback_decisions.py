import math

import pytest
from jev_frontiercut import p01_shortlist_eval as score
from jev_frontiercut import p01_shortlist_plan as prep
from jev_frontiercut import story_cut_audit as check
from jev_frontiercut import story_preview as joint
from jev_frontiercut import story_preview_eval as view
from jev_frontiercut import story_preview_select as pick
from jev_frontiercut import story_tolerance_eval as timing


def test_original_cut_and_match_are_accounted_separately():
    event = dict(id="A", start_s=6, action_s=7, end_s=8)
    row = dict(
        plan={"kept": [1, 3], "cuts": [[0.25, 7.62], [8.12, 10]]},
        forced=[],
        positions={"A": {"core": 1, "status": "core"}},
        events={"A": {}},
        scores={"strict": {"score": 3, "passed": ["A"]}},
    )
    outcome = score.stages(row, [event], [1, 2, 3])
    assert outcome["only_matching"] == ["A"]
    assert not outcome["phases"] and not outcome["whole"]
    row["plan"]["cuts"][0][1] = 7.91
    granted = score.stages(row, [event], [1, 2, 3])
    assert granted["phases"] == ["A"] and granted["only_matching"] == [] and granted["whole"] == []
    with pytest.raises(ValueError):
        score.stages(row, [event], [1])


def test_mask_keeps_real_negative_scores_and_excludes_remainder():
    known = {"2": {"p": dict(yes=0.1, no=0.7, unclear=0.2)}}
    assert prep.mask(4, known, [2]) == [-2, -2, -0.6, -2]
    for invalid in ([0], [2, 2], [3], []):
        with pytest.raises(ValueError):
            prep.mask(4, known, invalid)


def test_matched_all_and_filtered_rule_does_not_pick_an_improvement_at_only_eight():
    prior = {"8": dict(passed=["E"], score=2), "17": dict(passed=["E"], score=2)}
    assert not score.better(prior, {**prior, "8": dict(passed=["E"], score=3)})
    assert score.better(prior, {**prior, "17": dict(passed=["E"], score=3)})
    assert not score.better(prior, {**prior, "17": dict(passed=["E", "F"], score=1)})


def test_fragment_identifies_only_missing_words_and_respects_half_open_end():
    example = {"C1-0-0": [[4, 5, " We"], [5.3, 6, " built"], [6, 6.5, " it"]]}
    pair = check.fragments(5.1, 6, example)
    assert len(pair) == 1 and not pair[0]["full"]
    assert (pair[0]["left"], pair[0]["kept_words"], pair[0]["right"]) == ("We", "built", "it")
    assert pair[0]["head"] == 1.1 and pair[0]["tail"] == 0.5
    assert check.fragments(0, 4, example) == []
    assert check.fragments(4, 6.5, example)[0]["full"]
    assert check.fragments(4.2, 4.5, example) == []


def test_full_correct_precedes_alternate_mentions():
    same = dict(chapter="B", full=True)
    other = dict(chapter="C", full=True)
    partial = dict(chapter="B", full=False)
    assert check.classify("B1-0", [partial, other, same]) == "same"
    assert check.classify("B1-0", [partial, other]) == "wrong"
    assert check.classify("B1-0", [partial]) == "broken"
    assert check.classify("A1-1", [partial]) == "other_fragment"
    assert check.classify("B1-1", []) == "absent"


def test_playback_has_only_the_spoken_segments_in_their_original_order():
    def sample(i):
        return {
            "start": i,
            "end": i + 1,
            "words": dict(before="hidden", inside="said-" + str(i), after="hidden"),
            "frames": [{"path": str(i) + str(j)} for j in range(8)],
        }

    items = [sample(0), sample(2)]
    state, f = joint.playback(items, [0, 1])
    text = str(state)
    assert len(f) == 16 and f == items[0]["frames"] + items[1]["frames"]
    assert "hidden" not in text and text.index("said-0") < text.index("JUMP CUT") < text.index("said-2")
    for bad in ([1, 0], [0, 0], [0, 2], [0, 1, 1]):
        with pytest.raises(ValueError):
            joint.playback(items, bad)


def test_only_questions_are_reordered_and_option_slots_rotate():
    prompts = joint.tasks(["A?", "B?", "C?"])
    a, b = prompts.values()
    assert a == b and len(a) == 12 and list(a)[:4] == list(b)[:4][::-1]
    assert [next(iter(a[f"hall{i}"]["criteria"])) for i in range(3)] == ["yes", "no", "unclear"]


def test_assignment_uses_probabilities_of_the_requested_topic_and_no_reference():
    ids = list(range(6))
    rows = {}
    for d in joint.ORDERS:
        for mode in joint.MODES:
            tab = {}
            for j in range(3):
                for key in pick.evidence(ids[2 * j : 2 * j + 2], mode):
                    tab[key] = {
                        q: dict(yes=0.8 if i == j else 0.1) for i, q in enumerate((*joint.TOPICS, "general"))
                    }
            rows[f"{mode}_{d}"] = dict(table=tab)
    for mode in joint.MODES:
        assert pick.chapters(ids, rows, mode, "both", 0) == [0.8] * 3
        for delta in (None, 1, 2):
            assert pick.chapters(ids, rows, mode, "both", delta) == [0.1] * 3
    assert pick.best({"b": dict(mean=0.5, ids=[3]), "a": dict(mean=0.5, ids=[2])}) == "a"


def test_pairwise_match_is_counted_only_when_each_criterion_passes():
    baseline = {str(k): [7, 2] for k in range(328, 333)}
    enhanced = {**baseline, "330": [7, 3]}
    assert view.meets(baseline, enhanced)
    assert not view.meets(baseline, {**enhanced, "330": [6, 3]})
    assert not view.meets(baseline, {**enhanced, "331": [6, 3]})
    assert not view.meets(baseline, baseline)


def test_timing_denominator_uses_the_shorter_playback_excluding_cards():
    a = dict(seconds=330, cuts=[[0, 318]], chapters=[dict(cuts=[[0, 318]])])
    b = dict(seconds=329.7, cuts=[[1, 318.7]], chapters=[dict(cuts=[[1, 318.7]])])
    assert math.isclose(timing.coupling(a, b)["fraction"], 317 / 317.7)
    assert timing.coupling(a, b) == timing.coupling(b, a)
