from copy import deepcopy
from itertools import combinations

import pytest
from jev_frontiercut import story_factors as factors
from jev_frontiercut import story_factors_eval as factor_eval
from jev_frontiercut import story_headroom as limit
from jev_frontiercut import story_mapping as mapping
from jev_frontiercut import story_mapping_eval as map_eval


def scores(x):
    return dict(yes=x, no=1 - x, unclear=0.0)


def items():
    return [
        dict(
            start=i * 10,
            end=i * 10 + 10,
            scores=dict(goal=scores(v), end=scores(q), playable=scores(0.8), story=scores(1)),
        )
        for i, (v, q) in enumerate(
            [(0.5, 0.2), (0.7, 0.4), (0.9, 0.91), (0.2, 0.7), (0.1, 0.95), (0.7, 0.75), (0.8, 0.81)]
        )
    ]


def test_constrained_program_matches_exhaustive_search_including_neighbors():
    rows = items()
    arc = (("goal",), ("end", "goal"), ("end",))
    for need in (set(), {4}, {1, 5}, {0, 3, 4}, {2, 4, 6}):
        found = limit.solve(rows, need, arc, cap=30, min_seconds=28)
        feasible = []
        for i, j, k in combinations(range(len(rows)), 3):
            if not need <= {i, j, k} or (i + 0.5) / 7 > 0.30 or (k + 0.5) / 7 < 0.75:
                continue
            for role in ("goal", "end"):
                path = ((i, "goal"), (j, role), (k, "end"))
                feasible.append(sum(limit.decompose(rows, path).values()))
        if feasible:
            assert sum(limit.decompose(rows, found).values()) == pytest.approx(max(feasible))
        else:
            assert found == ()
    assert limit.solve(rows, {4}, arc, cap=29, min_seconds=28) == ()
    rows[3]["scores"]["story"] = scores(0.0)
    assert limit.solve(rows, {3}, arc, cap=30, min_seconds=28) == ()
    with pytest.raises(ValueError):
        limit.solve(rows, set(), arc, cap=32, min_seconds=31)


def test_continuous_diagnostic_requires_both_pieces_when_anchor_crosses_cut():
    rows = items()
    marks = dict(first=(8, 10), span=(9, 13), last=(60, 70))
    assert limit.required_rows(rows, marks) == dict(first={0}, span={0, 1}, last={6})
    rows[1]["start"] = 10.2
    with pytest.raises(ValueError):
        limit.required_rows(rows, marks)


def test_reassignment_preserves_marginals_and_keeps_non_role_outputs():
    src = items()
    backup = deepcopy(src)
    roles = ("goal", "end")
    for mode in mapping.MODES:
        assert mapping.assign(src, roles, roles, mode, "P08") == src
        remapped = mapping.assign(src, roles, roles[::-1], mode, "P08")
        assert all(t["scores"]["story"] == r["scores"]["story"] for t, r in zip(remapped, src, strict=True))
        old = [t["scores"]["end"]["yes"] for t in src]
        new = [t["scores"]["goal"]["yes"] for t in remapped]
        if mode == "answers":
            assert old == new
        else:
            assert sorted(new) == sorted(t["scores"]["goal"]["yes"] for t in src)
            assert sorted(range(len(old)), key=old.__getitem__) == sorted(
                range(len(new)), key=lambda i: (new[i], old[i])
            )
    with pytest.raises(ValueError):
        mapping.assign(src, roles, ("goal", "goal"), "rank", "P08")
    assert src == backup


def test_wrong_mappings_ties_failures_and_original_counted_separately():
    a = dict(hits=3, feasible=True, seconds=22, same=True, overlap=1.0, content=None)
    out = map_eval.describe(a, [a, dict(a, hits=5, same=False), dict(a, hits=0, feasible=False, same=False)])
    assert out["n"] == 3 and out["failed"] == 1 and out["unchanged"] == 1
    assert [out["hits"][k] for k in ("lower", "equal", "higher")] == [1, 1, 1]


def test_prompt_factorization_and_role_lock():
    cfg = {}
    for k in "am":
        cfg[k] = dict(
            goal=k,
            order=["goal0"],
            options=[["no", "unclear", "yes"]],
            questions=dict(
                goal0=dict(instructions=k, criteria={key: k + key for key in ("no", "unclear", "yes")})
            ),
        )
    backup = deepcopy(cfg)
    for t in factors.ARMS:
        v = factors.mix(t, cfg)
        assert v["goal"] == t[0] and v["questions"]["goal0"]["instructions"] == t[1]
        assert v["questions"]["goal0"]["criteria"]["yes"] == t[2] + "yes"
    assert cfg == backup
    cfg["m"]["options"][0].reverse()
    with pytest.raises(ValueError):
        factors.mix("amm", cfg)


def test_each_prompt_factor_uses_four_matched_contrasts():
    data = {
        t: dict(whole=3 * (t[0] == "m") + (1 if t[1] == "m" else -1) * (t[2] == "m")) for t in factors.ARMS
    }
    x = factor_eval.difference(data, "whole")
    assert all(len(v["pairs"]) == 4 for v in x.values())
    assert x["goal"]["mean"] == 3 and x["goal"]["consistent"]
    assert x["stem"]["mean"] == 1 and x["stem"]["consistent"]
    assert x["answers"]["mean"] == 0 and not x["answers"]["consistent"]
    del data["ama"]
    with pytest.raises(ValueError):
        factor_eval.difference(data, "whole")


def test_equal_weight_over_all_orderings_handles_interactions_and_negative_contributions():
    from jev_frontiercut.story_channels import contributions

    # An interaction adds 4 only when both first channels are present. Last channel always loses 1.
    values = [4 * (mask & 3 == 3) - int(bool(mask & 4)) for mask in range(8)]
    assert contributions(values, 3) == pytest.approx([2, 2, -1])
    with pytest.raises(ValueError):
        contributions(values[:-1], 3)


def test_six_role_swap_does_not_overwrite_playability_or_substance():
    from jev_frontiercut.story_channels import MAIN, ROLES, mixed

    left = [dict(scores={k: scores(0.2) for k in ROLES}, key="old")]
    right = [dict(scores={k: scores(0.7) for k in ROLES}, key="new")]
    row = mixed(left, right, MAIN)[0]
    assert row["key"] is None
    assert {k for k, p in row["scores"].items() if p["yes"] == 0.2} == {"playable", "story"}
    assert left[0]["scores"]["conflict"] == scores(0.2)


def test_actual_partial_prompt_changes_only_stems_in_three_rounds():
    from jev_frontiercut import story_channels as ch
    from jev_frontiercut import story_packet as packet

    order = [f"{role}{round_}" for round_ in range(3) for role in ch.ROLES]
    cfg = {}
    for source in "am":
        q = {
            k: dict(
                instructions=source + k,
                criteria={yes: source + " " + yes for yes in ["yes", "no", "unclear"]},
            )
            for k in order
        }
        cfg[source] = dict(
            goal=source, questions=q, order=order, options=[list(v["criteria"]) for v in q.values()]
        )
    before = deepcopy(cfg)
    for key in packet.KEYS:
        base, scope = key.split("_")
        p = packet.spec(key, cfg)
        assert p["goal"] == base[0] and list(p["questions"]) == order
        for k, q in p["questions"].items():
            assert q["criteria"] == cfg[base[-1]]["questions"][k]["criteria"]
            on = (k[:-1] in ch.ROLES[:6]) == (scope == "roles")
            assert q["instructions"] == ("m" if on else "a") + k
    assert cfg == before


def test_counts_unchanged_wording_separately_from_changed_wording():
    from jev_frontiercut import story_channels as ch
    from jev_frontiercut import story_packet_eval as check

    detail = {k: dict(n=186, flips=i, mae=i / 100) for i, k in enumerate(ch.ROLES)}
    result = check.aggregate(detail, ch.MAIN)
    assert result["untouched"]["flips"] == 13
    assert result["untouched"]["n"] == 372
    assert result["edited"]["n"] == 1116
    assert result["edited"]["mean_abs"] == pytest.approx(0.025)


@pytest.mark.parametrize("style", ["roles", "other"])
def test_joint_question_updates_preserve_each_other_group(style):
    from jev_frontiercut import story_channels as ch
    from jev_frontiercut import story_coupling, story_packet

    mask = story_packet.SUBSETS[style]
    arrays = [
        [dict(start=3, end=4, asr="same", scores={k: scores(x) for k in ch.ROLES})] for x in (0.1, 0.2, 0.3)
    ]
    before = deepcopy(arrays)
    out = story_coupling.variants(*arrays, mask)
    for i, k in enumerate(ch.ROLES):
        vals = [out[v][0]["scores"][k]["yes"] for v in ("assumed", "new_only", "unchanged_only", "whole")]
        assert vals == ([0.2, 0.3, 0.2, 0.3] if mask & (1 << i) else [0.1, 0.1, 0.3, 0.3])
    assert arrays == before
    with pytest.raises(ValueError):
        story_coupling.variants(*arrays, 0)
    arrays[2][0]["asr"] = "other"
    with pytest.raises(ValueError):
        story_coupling.variants(*arrays, mask)
