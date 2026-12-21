import copy
import math

import pytest
from jev_frontiercut import p01_factor as factor
from jev_frontiercut import p01_factor_eval as inspect
from jev_frontiercut import story_alone as alone
from jev_frontiercut import story_alone_plan as solo
from jev_frontiercut import story_chapters_view as ui
from jev_frontiercut import story_roles as source
from jev_frontiercut import story_roles_plan as role
from jev_frontiercut import story_slots as slots


def bank():
    prompts = {}
    for name in alone.FAMILIES:
        for suffix in ("", "_reverse"):
            topics = ("unused", *alone.TOPICS, "extra")
            order = topics if not suffix else topics[::-1]
            prompts[name + suffix] = dict(
                goal=name,
                questions={
                    k + str(i): dict(
                        instructions="Does the evidence inside this excerpt support the following statement? "
                        + k,
                        criteria={"yes": "Y", "no": "N", "unclear": "U"},
                    )
                    for i in range(3)
                    for k in order
                },
            )
    return prompts


def test_subsetting_preserves_individual_question_order():
    rows = bank()
    out = alone.assemble(rows)
    assert len(out) == 10 and len(out["auto"]["questions"]) == 9
    assert list(out["manual_reverse"]["questions"])[:3] == [k + "0" for k in alone.TOPICS[::-1]]
    for k in alone.TOPICS:
        assert list(out["auto_" + k]["questions"]) == [k + str(i) for i in range(3)]
    with pytest.raises(ValueError):
        alone.subset(rows["auto"], ("fake",))
    rows["auto"]["questions"].pop("davis1")
    with pytest.raises(ValueError):
        alone.assemble(rows)


def test_recombine_single_has_three_separate_costs():
    case = {
        "auto_" + topic: dict(cost={"forward_s": 4}, rows=[dict(index=0, scores={topic: i})])
        for i, topic in enumerate(alone.TOPICS)
    }
    result = solo.single(case, "auto")
    assert result["cost"]["forward_s"] == 12
    assert result["rows"][0]["scores"] == dict(zip(alone.TOPICS, range(3), strict=True))
    case["auto_hall"]["rows"][0]["index"] = 1
    with pytest.raises(ValueError):
        solo.single(case, "auto")


def test_noninferior_but_unchanged_is_not_a_gain():
    base = [[8, 2]] * 5
    higher = [[8, 3]] * 5
    assert not solo.improves(base, base)
    assert solo.improves(higher, base)
    assert not solo.improves([[7, 3]] * 5, base)
    with pytest.raises(ValueError):
        solo.improves(base, base[:2])
    assert role.success(higher, base)
    assert not role.success([[9, 2]] * 5, base)
    assert not role.success([[10, 0], [10, 0], [10, 3], [10, 0], [10, 0]], base)
    assert slots.qualifies([[9, 2]] * 5, base)
    assert not slots.qualifies([[9, 1]] * 5, base)


def test_roles_not_chosen_using_candidate_labels():
    auto = bank()["auto"]
    out = source.prompt(auto, "forward")["questions"]
    rev = source.prompt(auto, "reverse")["questions"]
    assert out == rev
    assert list(out)[:6] == list(reversed(list(rev)[:6]))
    for field in source.FIELDS:
        assert out[field + "2"]["criteria"] == auto["questions"]["chemistry2"]["criteria"]
    lines = [[0.5, 0, 1], [0.4, 0.5, 0.2]] * 3
    assert role.roles(lines, "correct")[:2] == [[0.5, 0, 1], [0.5, 1, 0]]
    assert role.roles(lines, "swap")[::2] == role.roles(lines, "correct")[1::2]
    assert role.roles(lines, "mean") == [[0.5, 0, 1]] * 6
    assert role.roles(lines, "maximum") == [[0.25, 0.25, 1]] * 6
    with pytest.raises(ValueError):
        role.roles(lines[:4], "swap")


def test_slot_count_preserves_penalty_and_role():
    opts = [dict(initial="W", start=0, end=53), dict(initial="i", start=56, end=105)]
    matrix = [[k / 4, 0.5] for k in (0, 0, 1, 1, 2, 2)]
    result = slots.matrix(matrix, opts, 3, 53)
    assert result[::3] == [pytest.approx([k / 4, 0.23]) for k in (0, 1, 2)]
    assert len(result) == 9 and result[1] == result[0]
    with pytest.raises(ValueError):
        slots.matrix(matrix, opts, 3, math.nan)
    with pytest.raises(ValueError):
        slots.matrix(matrix[::-1][1:] + [[0, 0]], opts, 2, 53)


def test_clock_and_current_frame_are_checked_in_inspector():
    rows = [dict(start=200 * i, end=200 * i + 106) for i in range(3)]
    parts = [dict(id=k, cuts=[[r["start"], r["end"]]]) for k, r in zip(alone.TOPICS, rows, strict=True)]
    edit = dict(chapters=parts, card_seconds=4, cuts=[k["cuts"][0] for k in parts])
    assert [z["play"] for z in ui.clip_map(edit, [0, 1, 2], rows)] == [4, 114, 224]
    with pytest.raises(ValueError):
        ui.clip_map(edit, [0, 2, 1], rows)


def test_factorial_edits_do_not_change_options_or_unrelated_questions():
    original = {
        k + str(i): dict(instructions=text, criteria=list(range(i)))
        for k, text in [
            ("live", factor.FILTER),
            ("rim", "a made live-ball layup"),
            ("made", "made?"),
            ("edit", "edit?"),
        ]
        for i in range(3)
    }
    guard = copy.deepcopy(original)
    for branch in factor.NEW:
        changed = factor.modify(original, branch)
        assert list(changed) == list(original)
        assert all(changed[x]["criteria"] == original[x]["criteria"] for x in original)
        assert {k[:-1] for k in changed if changed[k] != original[k]} == {
            "distance": {"rim"},
            "play": {"live"},
            "both": {"rim", "live"},
        }[branch]
    assert original == guard
    with pytest.raises(ValueError):
        factor.modify(changed, "both")


def test_equal_budget_starts_with_legal_clips_ranked_by_weakest_decision():
    def row(x, y):
        return {k: dict(yes=z, no=1 - z, unclear=0) for k, z in [("live", x), ("rim", y)]}

    blocks = [row(1, 1), row(0.9, 0.6), row(0.7, 0.7), row(0.4, 1), row(0.7, 0.7), row(1, 1)]
    assert factor.shortlist(blocks, 3) == [2, 4, 1]
    with pytest.raises(ValueError):
        factor.shortlist(blocks, 5)


def test_qualifying_factor_requires_every_arm():
    prev = {k: dict(passed=[1], score=2) for k in ("23_17", "111_17", "23_8", "111_8")}
    new = {**prev, "23_17": dict(passed=[1, 2], score=3)}
    assert inspect.meets(prev, new)
    assert not inspect.meets(prev, prev)
    assert not inspect.meets(prev, {**new, "111_8": dict(passed=[1, 2], score=1.9)})


def test_five_second_ownership_and_geometry_differ():
    obs = [dict(start=5 * i, end=5 * i + 5) for i in range(5)]
    events = [dict(start_s=8, action_s=9.3, end_s=11, id="A")]
    assert inspect.eligible([2], obs, events) == dict(core={}, whole=["A"])
    assert inspect.eligible([1, 2], obs, events) == dict(core={"A": 1}, whole=["A"])
