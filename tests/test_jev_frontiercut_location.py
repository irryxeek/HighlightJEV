"""Independent checks for shot outcome, evidence boundaries and quote controls."""

import pytest
from jev_frontiercut import p01_restart as ball
from jev_frontiercut import p01_restart_eval as review
from jev_frontiercut import story_context_trace as trace
from jev_frontiercut import story_quote as quote
from jev_frontiercut import story_quote_eval as assess


def prob(p):
    return dict(yes=p, no=1 - p, unclear=0.0)


def eligible(p):
    return dict(live=prob(p), rim=prob(p), made=prob(1 - p))


def test_recheck_pool_independent_of_original_shot_outcome():
    rows = [eligible(0.9 if j in (1, 4, 7) else 0.5) for j in range(9)]
    groups, swapped = ball.union_groups(dict(manual=rows, auto=rows[:5]))
    assert groups == {"manual": [1, 4, 7], "auto": [1, 4]}
    assert sorted(swapped.values()) == [1, 4, 7]
    assert all(abs(int(i) - j) >= 3 for i, j in swapped.items())


def test_keep_distant_donors():
    with pytest.raises(ValueError, match="Near donor"):
        ball.union_groups(dict(all=[eligible(0.9), eligible(0.9)]))
    with pytest.raises(ValueError, match="foreign"):
        ball.present([None] * 10, 1, "away", 3)


def test_only_replaced_outcomes_can_change():
    rows = [eligible(0.7), eligible(0.7)]
    assert ball.rescore(rows, [1], {"1": dict(p=prob(0.9))}) == pytest.approx([-0.4, 0.4])
    assert rows[1]["made"]["yes"] == pytest.approx(0.3)
    with pytest.raises(ValueError, match="Missing"):
        ball.rescore(rows, [0, 1], {"1": dict(p=prob(0.1))})


def test_win_requires_strictly_better_count_and_final_score():
    def k(n, s):
        return dict(passed=list(range(n)), score=s)

    assert review.strict_improvement(k(6, 8), [k(4, 7), k(5, 6)])
    assert not review.strict_improvement(k(6, 8), [k(4, 8)])
    assert not review.strict_improvement(k(6, 8), [k(6, 7)])
    assert not review.strict_improvement(k(6, 8), [])


def test_trace_priority_and_no_overlap():
    refs = dict(a={1, 2}, b={3, 4}, c={6, 7})
    category, details = trace.layer(refs, {1}, {2}, {3, 4, 6})
    assert category == "inside"
    assert details == dict(inside=["a"], near=["a"], extra=["b"], partial=["c"], none=[])
    with pytest.raises(ValueError, match="Overlapping"):
        trace.layer(refs, {1}, set(), {1})


def test_half_open_word_midpoints():
    assert trace.positions([(0, 1, "one"), (1, 2, "two")], 0.5, 1.5) == {0}


def speech():
    return dict(inside="One two three four FIVE six.", before="let the man speak a little", after="")


@pytest.mark.parametrize("i", range(6))
def test_every_rotation_has_one_inside_one_context_and_one_absent(i):
    text = speech()
    turns = quote.cases(i, text, "no one told me what happened")
    assert sorted(assess.exact(text, x) for x in turns) == ["absent", "before", "inside"]
    assert quote.cases(i, text, "one two three four five six") is None


def test_overlapping_quotes_are_caught_independently():
    with pytest.raises(ValueError, match="Non-unique"):
        assess.exact({"inside": "I can I can I can I can"}, "I can I can I can")


def test_format_changes_leave_frame_order_alone():
    for d, order in quote.ORDERS.items():
        text = speech()
        frames = [dict(path=p) for p in ("a", "b")]
        body = quote.state("brief", text, frames, d)["messages"][0]["content"]
        assert [r["image_url"]["url"] for r in body if r["type"] == "image_url"] == ["a", "b"]
        assert [r["text"].splitlines()[0] for r in body[1:4]] == [quote.SECTIONS[k] for k in order]


def test_check_pairs_ties_and_crosstalk():
    assert assess.winner(prob(0.5)) == "tie"
    with pytest.raises(ValueError, match="response"):
        assess.winner(dict(yes=1, no=0.5, unclear=0))
    x = dict(index=2, phrase="rain", truth="before", expected="no", correct=True)
    y = dict(x, correct=False)
    assert assess.changes([x], [y])["no"] == dict(broken=1, fixed=0)
    with pytest.raises(ValueError, match="Mismatched"):
        assess.changes([x], [dict(y, index=3)])


def test_threshold_checks_both_recall_and_context_errors():
    def k(n, m):
        return dict(classes=dict(inside=dict(correct=n), context=dict(calls=dict(yes=m))))

    assert assess.decide(dict(original=k(12, 3), marked=k(12, 2)))
    assert not assess.decide(dict(original=k(12, 3), marked=k(11, 1)))
    assert not assess.decide(dict(original=k(12, 3), marked=k(15, 3)))


def test_marked_needs_comparison_with_both_controls():
    from jev_frontiercut.story_transfer_eval import comparisons

    high = [[3, 1]] * 5
    low = [[1, 0]] * 5
    assert comparisons(high, {"long": low, "short": low})["qualifies"]
    assert not comparisons(high, {"long": high, "short": low})["qualifies"]
    assert not comparisons(high, {"long": [[1, 2]] * 5, "short": low})["qualifies"]
    with pytest.raises(ValueError, match="Both control"):
        comparisons(high, {"long": low})


def test_duration_restored_even_if_selector_fails(monkeypatch):
    from jev_frontiercut import story_transfer_plan as grid

    def fail(code, obs, scores):
        raise ValueError("Expected failure")

    seconds = grid.base.BUDGET["P08"]
    monkeypatch.setattr(grid.base, "choose", fail)
    monkeypatch.setattr(grid.ctx, "check_resource", lambda: None)
    with pytest.raises(ValueError, match="Expected failure"):
        grid.select("P08", 999, [], {"direct": []}, "sample")
    assert grid.base.BUDGET["P08"] == seconds
