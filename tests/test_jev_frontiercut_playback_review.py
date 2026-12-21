import pytest
from jev_frontiercut import p01_playback as source
from jev_frontiercut import p01_playback_plan as plan
from jev_frontiercut import p01_remove_eval as judgments
from jev_frontiercut import p01_remove_plan as reverse
from jev_frontiercut import p01_rim_eval as single


def test_locked_cuts_and_matching_durations():
    assert source.clip_id(2, 11.5) == "4_23"
    with pytest.raises(ValueError):
        source.clip_id(2, 11)
    clips = {"a": {"start": 0, "end": 9.5}, "b": {"start": 12, "end": 21.5}, "c": {"start": 24, "end": 38.5}}
    assert plan.matched(clips, list(clips), ["a", "c"], dict(a=1, b=2, c=0)) == ["b", "c"]
    assert plan.matched(clips, list(clips), ["b"], dict(a=1, b=1, c=2)) == ["a"]
    with pytest.raises(ValueError):
        plan.matched(clips, list(clips), ["b", "b"], dict(a=1, b=1, c=2))


def test_semantic_agreement_keeps_abstentions_separate():
    yes = dict(yes=0.85, no=0.1, unclear=0.05)
    no = dict(yes=0.1, no=0.85, unclear=0.05)
    uncertain = dict(yes=0.1, no=0.1, unclear=0.8)
    assert all(reverse.reconcile(yes, no)["decision"].values())
    assert not any(reverse.reconcile(no, yes)["decision"].values())
    r = reverse.reconcile(no, no)
    assert r["slots"] == "no_no" and not r["decision"]["ready"] and r["decision"]["allow"]
    assert r["scores"]["mean"] == 0 and not r["decision"]["mean"]
    unclear = reverse.reconcile(uncertain, uncertain)["decision"]
    assert unclear["veto"] and unclear["both"] and not unclear["mean"]


def test_dependency_on_time_and_labels():
    totals = judgments.pairs(
        {"a": dict(s=2), "b": dict(s=3), "c": dict(s=2), "d": dict(s=3)},
        {"a": True, "b": False, "c": False, "d": True},
        {"a": 9.5, "b": 9.5, "c": 9.5, "d": 14.5},
    )
    assert totals["s"] == dict(right=0, wrong=1, tied=1, n=2)


def test_fast_first_pass_alone_does_not_replace_controls():
    settings = {"111": {str(n): {"phases": ["E1"]} for n in [8, 17]}}
    old = dict(score=1, continuous=1, focus=0.4)
    answer = single.adequate(
        settings, settings, old, dict(old, focus=0.3), dict(forward_s=2), dict(forward_s=1)
    )
    assert answer == dict(fixed=True, natural=False, faster=True, meets=False)
    assert not single.adequate(settings, settings, old, None, dict(forward_s=2), dict(forward_s=1))
