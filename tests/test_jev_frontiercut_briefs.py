import pytest
from jev_frontiercut import briefs


def row(a, b, scores):
    return dict(
        start=a,
        end=b,
        verdict={key: dict(supported=score > 0.5, p={"yes": score}) for key, score in scores.items()},
    )


def test_contiguous_event_selection_and_clipping():
    values = [(1, 1), (1, 1), (1, 0), (0, 1), (1, 1)]
    rows = [
        row(3 * i, 3 * i + 3, dict(part0=action, original=live, general=1))
        for i, (action, live) in enumerate(values)
    ]
    out = briefs.plan(rows, briefs.BRIEFS["ride"])
    assert out["assignments"] == [0, 1, 4]
    assert out["cuts"] == [[0, 7], [11, 15]]
    assert briefs.plan(rows, briefs.BRIEFS["ride"], True)["cuts"] == [[0, 15]]


def test_sequence_assignment_does_not_force_an_unsupported_chapter():
    case = dict(roles=["background", "reason", "resolution"], cap=20)
    rows = [
        row(j * 10, j * 10 + 10, dict(part0=a, part1=b, part2=0.2))
        for j, (a, b) in enumerate([(0.65, 0.7), (0.95, 0.9), (0.85, 0.6)])
    ]
    # Best global allocation can differ from a greedy early choice.
    rows[2]["verdict"]["part1"]["p"]["yes"] = 0.58
    assert briefs.plan(rows, case) == dict(assignments=[[0, 0], [1, 1]], cuts=[[0, 20]])


def test_strict_budget_on_nonadjacent_segments():
    rows = [row(0, 7, dict(part0=1, part1=0)), row(9, 15, dict(part0=0, part1=0.8))]
    assert briefs.plan(rows, dict(roles=["x", "y"], cap=12))["cuts"] == [[0, 7]]


def test_speech_boundary_and_long_silent_tail():
    words = [[0, 5, "Speech."], [6, 10, "More."], [11, 18, "Done."]]
    spans = briefs.candidates(words, 68, dict(length=16, cap=40))
    assert spans[0][0] == 0 and spans[-1][1] == 68
    assert all(e > s and e - s <= 24 for s, e in spans)
    assert all(a[1] == b[0] for a, b in zip(spans[:-1], spans[1:], strict=True))
    for a, b, _ in words:
        assert not any(a < e < b for s, e in spans)
    assert len(briefs.candidates([], 82, dict(length=25, cap=100))) > 1


def test_order_consistency_on_normalized_choices():
    answers = {
        f"part0_{i}": dict(choice="yes" if i == 0 else "no", probabilities=dict(yes=p, no=1 - p, unclear=0))
        for i, p in enumerate([0.9, 0.3])
    }
    r = briefs.combine(answers)["part0"]
    assert r["choices"] == ["yes", "no"] and r["supported"] and r["p"]["yes"] == pytest.approx(0.6)


def test_invalid_ranges_do_not_get_silently_reordered():
    with pytest.raises(ValueError):
        briefs.candidates([[3, 1, "a"]], 30, dict(length=15, cap=20))
    with pytest.raises(ValueError):
        briefs.union([(1, 0)])


def test_six_permutations_include_the_original_labels_exactly_once():
    from jev_frontiercut import permute

    for name in briefs.BRIEFS:
        qs = permute.additions(name)
        permute.verify(name, qs)
        qs.pop(next(iter(qs)))
        with pytest.raises(ValueError, match="six"):
            permute.verify(name, qs)


def test_balance_positions_and_reject_missing_views():
    from jev_frontiercut import permute

    data = {
        k: permute.vote(dict(yes=p, no=1 - p, unclear=0))
        for k, p in zip(permute.ORDERS, [0.8, 0.25, 0.3], strict=True)
    }
    assert not permute.combine(data)["supported"]
    data.pop("no")
    with pytest.raises(ValueError):
        permute.combine(data)
