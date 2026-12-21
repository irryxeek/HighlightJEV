import json
from copy import deepcopy

import pytest
from jev_frontiercut import story_bridge as job
from jev_frontiercut import story_bridge_contrast as ctl
from jev_frontiercut import story_bridge_decide as edit
from jev_frontiercut import story_bridge_eval as audit
from jev_frontiercut import story_bridge_pairs as pairs

from highlightjev.contracts import digest


def row(text="A specific detail.", speaker=(0.75, 0.12, 0.13)):
    p = dict(zip(("yes", "no", "unclear"), speaker, strict=True))
    return dict(start=0.8, end=3.9, asr=dict(inside=text), scores={"story": p, "guest": p})


def test_source_filters_interview_protect_speaker_and_word_boundary():
    assert job.eligibility("P05", row(), [])
    assert not job.eligibility("P05", row("Not complete"), [])
    assert not job.eligibility("P05", row("Question? Answer."), [])
    assert not job.eligibility("P05", row(speaker=(0.24, 0.52, 0.24)), [])
    assert not job.eligibility("P08", row(), [(0.5, 0.95, "cut")])
    assert not job.eligibility("P08", row(), [(3.8, 4.2, "cut")])
    assert job.eligibility("P08", row("What next?"), [(0.8, 3.9, "word")])
    assert not job.eligibility("P08", row("…"), [])


def test_nomination_uses_earliest_last_best_highlight_and_following_words_only():
    d = {
        str(n): dict(highlight=hi, shared=word)
        for n, hi, word in [
            (1, 0.3, 0.4),
            (3, 0.6, 0.5),
            (9, 0.7, 0.3),
            (11, 0.2, 0.2),
            (7, 0.3, 0.58),
            (4, 0.7, 0.2),
        ]
    }
    assert job.options(d) == ["1", "4", "7", "11"]
    assert job.options({"5": d["1"]}) == ["5"]
    assert job.options({}) == []
    assert job.join_score("Red, sky", "blue sky") == pytest.approx(1 / 3)


def movie():
    return dict(
        cuts=[[0, 90], [110, 210]],
        duration=190,
        beats=[{"index": 0, "start": 0, "end": 90}, {"index": 3, "start": 110, "end": 210}],
        review_needed=[],
    )


def alternatives():
    return {
        "1": dict(text="how we met", interval=[90, 110], highlight=0.72),
        "2": dict(text="as you know", interval=[93, 99], highlight=0.26),
    }


def test_contiguous_movie_shots_join_without_deleting_footage():
    start = movie()
    gap = dict(i=0, pool=alternatives(), left=[0, 90], right=[110, 210])
    joined = edit.insert("P08", start, gap, "1", alternatives())
    assert joined["cuts"] == [[0, 210]]
    assert joined["duration"] == 210
    assert [b["index"] for b in joined["beats"]] == [0, 1, 3]
    assert joined["review_needed"] == [1]
    assert start == movie()
    middle = edit.insert("P08", start, gap, "2", alternatives())
    assert middle["cuts"] == [[0, 90], [93, 99], [110, 210]]
    with pytest.raises(ValueError):
        edit.insert("P08", start, gap, "1", {"1": dict(interval=[89, 104])})
    with pytest.raises(ValueError):
        edit.insert("P08", start, dict(gap, i=1), "2", alternatives())


def talk():
    cuts = [[0, 90], [110, 210], [240, 280], [290, 360]]
    chapters = [
        dict(id=k, title=k, cuts=cuts[i : i + 2], rows=[[0, 0], [3, 3]]) for k, i in (("a", 0), ("b", 2))
    ]
    return dict(chapters=chapters, cuts=cuts, card_seconds=1, seconds=302)


def test_interview_does_not_cross_cards_or_change_previous_cuts():
    p = talk()
    g = dict(i=0, chapter="a", pool=alternatives(), left=[0, 90], right=[110, 210])
    result = edit.insert("P05", p, g, "2", alternatives())
    assert p == talk()
    assert result["seconds"] == 308
    assert result["cuts"] == [[0, 90], [93, 99], [110, 210], [240, 280], [290, 360]]
    assert result["chapters"][1] == p["chapters"][1]
    with pytest.raises(ValueError, match="card"):
        edit.insert(
            "P05", p, dict(g, i=1, left=[110, 210], right=[240, 280]), "2", {"2": dict(interval=[210, 223])}
        )


def test_over_budget_option_remains_out_even_when_especially_high():
    p = movie()
    p["cuts"][1][1] = 301
    p["duration"] = 281
    words = [(1, 10, "it happened."), (120, 150, "as you know.")]
    a = job.openings("P08", "s", p, words, alternatives())
    assert a["s/0"]["short"] == ["2"]
    empty = job.openings("P08", "s", p, words[:1], alternatives())
    assert empty["s/0"]["pool"] and not empty["s/0"]["short"]
    with pytest.raises(ValueError, match="Timing"):
        edit.insert("P08", p, dict(a["s/0"], pool=alternatives()), "1", alternatives())


def test_next_utterance_required_and_no_order_or_reference_identifiers():
    q = job.request("edit", "topic", "before", "after", "middle")
    text = q["state"]["messages"][0]["content"][0]["text"]
    body = json.loads(text.split("\n", 1)[1])
    assert set(body) == {"brief", "chapter", "PREVIOUS", "NEXT", "proposed excerpt"}
    assert body["proposed excerpt"] == "middle"
    assert len(q["questions"]) == 9
    for k in job.QUESTIONS:
        assert {next(iter(q["questions"][k + str(i)]["criteria"])) for i in range(3)} == set(job.OPTIONS)
    with pytest.raises(ValueError):
        job.request("edit", "topic", "before", "", "middle")


def belief(yes):
    return {name: {"yes": yes, "no": round(0.9 - yes, 5), "unclear": 0.1} for name in job.QUESTIONS}


def vote(before, after, k=1, n=8):
    h = edit.decision(belief(before), belief(after), dict(highlight=0.42, shared=0.12, seconds=n))
    return dict(option=str(k), **h)


def test_lift_requires_restored_confidence_and_positive_post_score():
    assert not vote(0.62, 0.53)["accept"]["lift"]
    assert not vote(0.1, 0.32)["accept"]["lift"]
    assert not vote(0.53, 0.53)["accept"]["lift"]
    assert vote(0.1, 0.54)["accept"]["lift"]
    assert vote(0.62, 0.53)["accept"]["add"]
    assert vote(0.1, 0.32)["accept"]["raw"]


def test_only_across_gap_priorities_can_reverse_after_subtraction():
    a = vote(0.2, 0.6, 2)
    b = vote(0.2, 0.78, 3)
    c = vote(0.7, 0.78, 4)
    assert edit.choose({"a": a, "b": b}, "lift") == "b"
    assert edit.choose({"a": a, "c": c}, "lift") == "a"
    assert edit.choose({"a": a, "c": c}, "add") == "c"
    assert edit.choose({"a": a, "c": c}, "highlight", 7) is None
    assert edit.choose({"b": b, "a": a}, "seconds") == "a"


def test_execution_locks_both_guards_and_true_duration_cap():
    plan = movie()
    gaps = job.openings("P08", "x", plan, [(8, 9, "earlier"), (120, 140, "as you know")], alternatives())
    keys = {"none": "no", "1": "hi", "2": "topic"}
    gaps["x/0"]["keys"] = keys
    h = dict(code="P08", starts={"x": plan}, legal=alternatives(), gaps=gaps)
    obs = dict(inputs=digest(h), answers={"no": belief(0.7), "hi": belief(0.52), "topic": belief(0.8)})
    g = edit.select(h, obs)
    assert g["choices"]["x_lift"] == "x/0@2"
    assert g["choices"]["x_highlight"] == "x/0@1"
    assert g["choices"]["x_highlight_cap"] == "x/0@2"
    obs["answers"]["topic"] = belief(0.2)
    g = edit.select(h, obs)
    assert g["choices"]["x_lift"] is None and g["choices"]["x_highlight_cap"] is None
    assert g["choices"]["x_raw"] == "x/0@1"
    h["starts"]["x"]["duration"] = 30
    with pytest.raises(ValueError, match="drift"):
        edit.select(h, obs)


def test_full_coverage_needs_unbroken_source():
    assert pairs.covers([[0, 5], [5, 11]], dict(start=4, end=8))
    assert not pairs.covers([[0, 5], [5.1, 11]], dict(start=4, end=8))
    assert not pairs.covers([[4.1, 12]], dict(start=4, end=8))


def test_credit_requires_correct_chapter_and_previously_present_late_speech():
    p = talk()
    w = {
        "m": dict(group="a", early=dict(start=92, end=96), late=dict(start=131, end=140)),
        "n": dict(group="b", early=dict(start=92, end=96), late=dict(start=131, end=140)),
    }
    a = pairs.presence(p, w)
    q = deepcopy(p)
    q["chapters"][0]["cuts"].insert(1, [91, 97])
    b = pairs.presence(q, w)
    assert a == {"m": [False, True], "n": [False, False]}
    assert b["n"] == [False, False]
    assert pairs.changes(a, b) == dict(restored=["m"], added_tail=[], new_pair=[])
    with pytest.raises(ValueError):
        pairs.changes(b, a)


def test_two_appearances_of_the_same_clip_count_one_fact():
    row = dict(
        gap="x",
        option="3",
        diff=dict(whole=["a"], restored=["r"], parts=[], points=[], added_tail=[], new_pair=[]),
    )
    stats = audit.summarize([row, dict(row, gap="y")])["restored"]
    assert stats == dict(n=2, by_gap=["x", "y"], unique=["r"], by_source=["3"])


def test_unmatched_control_fails_and_each_source_used_once_per_condition():
    x = {str(i): dict(early=dict(text="word " * (i + 1))) for i in range(9)}
    p = ctl.permutation(x, 3)
    assert set(p.values()) == set(p) == set(x)
    assert all(k != v for k, v in p.items())
    with pytest.raises(ValueError):
        ctl.permutation(x, 2)


def test_repeat_checks_do_not_count_constant_decisions_as_sensitivity():
    choices = {"a": vote(0.1, 0.53), "b": vote(0.1, 0.53), "c": vote(0.3, 0.2, 2)}
    assert audit.sensitivity(choices)["1"]["changes"] == []
    choices["a"] = vote(0.7, 0.53)
    assert audit.sensitivity(choices)["1"]["changes"] == ["lift"]


def test_control_holds_the_cue_and_the_next_line_separately():
    from jev_frontiercut import story_bridge_contrast_eval as ev

    def item(margin):
        return dict.fromkeys(ev.ARMS, margin) | dict(accepted=margin > 0)

    records = {"x": dict(own=item(0.1), other=item(-0.1)), "y": dict(own=item(0.3), other=item(0.2))}
    result = ev.compare(records, {"x": "y", "y": "x"})
    assert result["passes"] == {"yes_no": 1, "yes_yes": 1}
    assert result["methods"]["lift"]["counts"] == [{"matched": 2}, {"other": 1, "matched": 1}, {"matched": 1}]
    with pytest.raises(ValueError):
        ev.compare(records, {"x": "x", "y": "y"})


def test_synthetic_control_subtracted_support_check():
    from jev_frontiercut import story_bridge_contrast_eval as ev

    for a, b in ((0.2, 0.45), (0.2, 0.6), (0.85, 0.5)):
        obs = ev.candidate(belief(b), belief(a), 0.17)
        assert obs["accepted"] == vote(a, b)["accept"]["lift"]
        assert obs["lift"] == vote(a, b)["score"]["lift"]


def test_frontier_reports_target_once_at_most_advanced_stage():
    from jev_frontiercut import story_bridge_rank as rank

    labels = {
        "m": dict(spoken=True, short=False, diff={"restored": ["x", "y"]}),
        "n": dict(spoken=True, short=True, diff={"restored": ["x", "z"]}),
        "o": dict(spoken=True, short=True, diff={"restored": ["w"]}),
    }
    tracks = rank.trace(labels, {"n": vote(0.3, 0.72), "o": vote(0.74, 0.72)}, "n", "restored")
    assert {k: x["last"] for k, x in tracks.items()} == dict(x="kept", z="kept", y="not_sent", w="no_gain")
    assert rank.reason("n", labels["n"], {"n": vote(0.21, 0.3)}, None) == "not_supported"


def test_top_in_chosen_gap_is_unchanged_by_subtracting_direct_cut():
    from jev_frontiercut import story_bridge_rank as rank

    a = dict(vote(0.25, 0.7, k=1), gap="x", distance=3)
    b = dict(vote(0.25, 0.55, k=2), gap="x", distance=0)
    c = dict(vote(0.8, 0.85, k=3), gap="y", distance=5)
    checks = rank.diagnostics({"a": a, "b": b, "c": c}, "a")
    assert checks["post"] == "c" and checks["gap_post"] == "a" and checks["gap_next"] == "b"
    with pytest.raises(ValueError):
        rank.diagnostics({"a": a, "b": b, "c": c}, "b")


def test_correct_time_seek_after_joined_shot_and_interview_card():
    from jev_frontiercut import story_bridge_view as viewer

    for code, p, first in [("P05", talk(), 91.0), ("P08", movie(), 90.0)]:
        g = dict(i=0, chapter="a", pool={"1": {"seconds": 20}}, left=[0, 90], right=[110, 210])
        out = edit.insert(code, p, g, "1", alternatives())
        assert viewer.matched_mark(code, out, g, "1") == [first, first + 20]
