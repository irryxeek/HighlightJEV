from copy import deepcopy

import pytest
from jev_frontiercut import story_equal as equal
from jev_frontiercut import story_equal_eval as check
from jev_frontiercut import story_rotate as rotate


def rows():
    return [
        dict(start=t, end=t + 2, scores={"topic": dict(yes=high, no=1 - high, unclear=0)})
        for t, high in zip((0, 2, 5, 9, 13, 24), (0.7, 0.8, 0.54, 0.94, 0.98, 0.51), strict=True)
    ]


def test_matched_second_stage_never_replaces_first_round_or_repeats_a_request():
    batch = rows()
    old = deepcopy(batch)
    order = equal.policies(batch, {1, 4}, 4, "trial")
    assert batch == old
    assert order["near"] == [[0, 1, 2, 4]]
    assert order["uncertain"] == [[1, 2, 4, 5]]
    assert len(order["random"]) == 100
    assert equal.policies(batch, {1, 4}, 4, "trial") == order
    assert equal.policies(batch, {1, 4}, 4, "new")["random"] != order["random"]
    for group in order.values():
        for draw in group:
            assert len(draw) == len(set(draw)) == 4
            assert {1, 4} <= set(draw) <= set(range(6))


def test_total_strategy_can_use_every_position_and_rejects_infeasible_budgets():
    batch = rows()
    direct = equal.policies(batch, set(), 2, "overall")
    assert direct["uncertain"] == [[2, 5]]
    assert "near" not in direct
    for fixed, size in [({5}, 1), ({8}, 2), (set(), 7)]:
        with pytest.raises(ValueError):
            equal.policies(batch, fixed, size, "overall")


def test_controls_report_content_swaps_and_keep_duplicate_draw_weights():
    evidence = {"first": [0, 1], "second": [2, 3]}
    original = {"cuts": [[0, 1]], "duration": 1}
    other = {"cuts": [[2, 3]], "duration": 1}
    changed = check.score("P08", other, evidence, original, {"first"})
    assert changed["whole"] == 1 and changed["restored"] == ["second"] and changed["lost"] == ["first"]
    assert not changed["same"] and changed["iou"] == 0
    same = check.score("P08", original, evidence, original, {"first"})
    skipped = check.score("P08", None, evidence, original, {"first"})
    data = check.summarize([changed, changed, same, skipped])
    assert data["same"] == 0.25 and data["feasible"] == 0.75
    assert data["restored"] == {"second": 0.5} and data["lost"] == {"first": 0.75}


@pytest.mark.parametrize("count", [5, 8])
@pytest.mark.parametrize("base", ["initial", "novel"])
def test_rotations_keep_question_content_and_option_order(count, base):
    names = [f"item{i}_" for i in range(count)]
    bank = {x + str(k): {"criteria": {k: "1", k + 1: "2"}} for k in range(3) for x in names}
    original = deepcopy(bank)
    plans = rotate.layouts({"questions": bank}, names, "test", base)
    assert bank == original
    for query in plans.values():
        assert query == bank
        assert all(list(v["criteria"]) == list(original[k]["criteria"]) for k, v in query.items())
    for arm in ("fixed", "rotate"):
        forward = list(plans[arm + "_front"])
        backward = list(plans[arm + "_back"])
        for j in range(0, 3 * count, count):
            assert forward[j : j + count][::-1] == backward[j : j + count]
        for r in names:
            offsets = {forward.index(r + str(k)) % count for k in range(3)}
            assert len(offsets) == (1 if arm == "fixed" else 3)


def test_pair_stability_checks_input_and_keys():
    a = rows()
    b = deepcopy(a)
    b[1]["scores"]["topic"] = {"yes": 0.1, "no": 0.9, "unclear": 0}
    for row in a + b:
        row["asr"] = {"inside": "hello"}
    info = {"arm_front": {"rows": a}, "arm_back": {"rows": b}}
    result = rotate.stability(info, "arm")
    assert result["flips"] == 1 and result["n"] == 6
    assert result["mae"] == pytest.approx(0.7 / 6)
    b[0]["asr"]["inside"] = "no longer the same evidence"
    with pytest.raises(ValueError):
        rotate.stability(info, "arm")


def test_contest_prefers_a_plausible_alternative_over_a_unanimous_clip():
    from jev_frontiercut.story_contest import order

    candidates = rows()
    # Candidate #0 is unanimous, #2 is an excluded but plausible new excerpt.
    ranking, votes = order(
        candidates, {"all": {0, 1}, "b": {0, 2}, "c": {0, 2}, "d": {0, 1}, "skipped": None}
    )
    assert votes == [0, 4, 4, 0, 0, 0]
    assert ranking[:3] == [1, 2, 0]
    with pytest.raises(ValueError):
        order(candidates, {"all": {0, 1}, "b": {9}})
    with pytest.raises(ValueError):
        order(candidates, {"all": None, "b": {1}})


def test_contest_pair_metric_and_budget_are_independent_of_reference_agreement():
    from jev_frontiercut import story_contest_eval as evaluate

    from highlightjev.contracts import digest

    def make(n):
        return {"cuts": [[n, n + 1]], "duration": 1, "beats": [{"index": n}]}

    films = [make(i) for i in (0, 1)]
    keys = [digest(equal.compact(p)) for p in films]

    def arm(i):
        def trial(j, n):
            return [{"edl": keys[j], "calls": n}]

        return (
            {"requests": {"kept": [[0]]}},
            {
                "plans": dict(zip(keys, films, strict=True)),
                "trials": {
                    "all": trial(0, 2),
                    "kept": trial(i, 1),
                    "compete": trial(1, 1),
                    "initial": trial(0, 0),
                },
            },
        )

    result = evaluate.annotate("P08", (arm(0), arm(1)), {"goal": [0, 1]})
    assert result["kept"]["summary"]["iou"] == 0
    assert result["compete"]["summary"]["calls"] == [1, 1]
    assert result["compete"]["summary"]["iou"] == 1
    assert result["compete"]["summary"]["whole"] == [0, 0]
    assert result["compete"]["summary"]["same"] == [0, 0]


def test_evidence_polarity_rotation_preserves_action_text_at_every_slot():
    from jev_frontiercut import p01_adaptive, p01_keep, pilot

    positive = pilot.tasks(p01_adaptive.SPEC)
    negative = pilot.tasks(p01_keep.SPEC)
    assert list(positive) == list(negative)
    for key, first in positive.items():
        second = negative[key]
        assert first["instructions"] != second["instructions"]
        assert list(first["criteria"].values()) == list(second["criteria"].values())
        assert [p01_keep.REVERSE[k] for k in first["criteria"]] == list(second["criteria"])


@pytest.mark.parametrize(
    "uncertain", [dict(yes=0.15, no=0.2, unclear=0.65), dict(yes=0.45, no=0.45, unclear=0.1)]
)
def test_both_questions_must_authorize_removal_and_abstention_is_not_an_opposite(uncertain):
    from jev_frontiercut.p01_keep import decide

    yes = {"yes": 0.8, "no": 0.1, "unclear": 0.1}
    no = {"yes": 0.1, "no": 0.8, "unclear": 0.1}
    original = dict(head=yes, tail=yes)
    out = decide(original, dict(head=no, tail=uncertain))
    assert out["inverse"] == ("trim", "unclear")
    assert out["agree"] == [True, False]
    out = decide(original, dict(head=yes, tail=yes))
    assert out["inverse"] == ("keep", "keep")
    assert out["agree"] == [False, False]
