"""Invariants for the offline visibility comparison. No model or archive dependency."""

from copy import deepcopy

import pytest
from jev_frontiercut import story_blocks as blocks
from jev_frontiercut import story_blocks_eval as comparison
from jev_frontiercut import story_channels as channels


@pytest.mark.parametrize(
    "code,roles", [("P05", ("guest", "chemistry", "hall", "davis", "essential")), ("P08", channels.ROLES)]
)
def test_unchanged_options_and_complete_triplets(code, roles):
    data = {r + str(i): {"role": r, "round": i} for i in range(3) for r in roles}
    before = deepcopy(data)
    a, b = blocks.partitions(code, roles, data, "split")
    assert len(b) == 6
    assert set(a).isdisjoint(b) and {**a, **b} == data
    for group in (a, b):
        assert list(group) == [k for k in data if k in group]
    assert (
        blocks.partitions(code, roles, data, "masked")
        == blocks.partitions(code, roles, data, "joint")
        == [data]
    )
    assert before == data
    with pytest.raises(ValueError):
        blocks.partitions(code, roles, dict(reversed(data.items())), "split")


def record(n=2, calls=2, questions=48, image=448, text=1200):
    return dict(
        rows=list(range(n)),
        cost=dict(calls=calls, questions=questions, visual_tokens=image, logical_tokens=text),
    )


def test_mask_is_token_matched_and_split_pays_for_both_contexts():
    baseline = record()
    blocks.validate("masked", baseline, baseline, 2)
    blocks.validate("split", record(calls=4, image=896, text=1630), baseline, 2)
    for mode, value in [
        ("joint", dict(baseline, order=["new"])),
        ("masked", record(text=1199)),
        ("split", record(calls=4)),
        ("split", record(questions=24, calls=4, image=896)),
        ("split", record(image=896)),
    ]:
        with pytest.raises(ValueError):
            blocks.validate(mode, value, baseline, 2)


def row(s):
    return dict(
        key=[s + "roles", s + "other"], start=1, end=3, asr="same", scores={k: s for k in channels.ROLES}
    )


@pytest.mark.parametrize("mask", [channels.MAIN, channels.ALL ^ channels.MAIN])
def test_split_crosses_must_match_both_frozen_keys_and_predictions(mask):
    old, new = [row("a")], [row("b")]
    cross = channels.mixed(old, new, mask)
    cross[0]["key"] = ["broles", "aother"] if mask == channels.MAIN else ["aroles", "bother"]
    comparison.check_pair(old, new, cross, mask)
    bad = deepcopy(cross)
    bad[0]["key"].reverse()
    with pytest.raises(ValueError):
        comparison.check_pair(old, new, bad, mask)
    bad = deepcopy(cross)
    bad[0]["scores"]["identity"] = "changed"
    with pytest.raises(ValueError):
        comparison.check_pair(old, new, bad, mask)
    bad = deepcopy(cross)
    bad[0]["end"] = 3.2
    with pytest.raises(ValueError):
        comparison.check_pair(old, new, bad, mask)


def test_unobtainable_edit_is_distinct_from_matching_edit():
    assert comparison.compare(None, None) == dict(same=False, iou=None, feasible=[False, False])
    assert comparison.compare({"cuts": [[1, 3]]}, {"cuts": [[1, 2], [2, 3]]}) == dict(
        same=False, iou=1.0, feasible=[True, True]
    )


def test_role_membership_matches_independent_cuts():
    from jev_frontiercut.story_watch import assign

    obs = [dict(start=1, end=2), dict(start=2, end=4), dict(start=5, end=6)]
    ch = dict(chapters=[dict(id="chemistry", rows=[[0, 1]])], cuts=[[1, 4]])
    beat = dict(beats=[dict(index=2, role="goal")], cuts=[[5, 6]])
    assert assign(ch, "P05", obs) == ["chemistry", "chemistry", None]
    assert assign(beat, "P08", obs) == [None, None, "goal"]
    assert assign(None, "P08", obs) == [None, None, None]
    with pytest.raises(ValueError):
        assign(dict(beat, cuts=[[1, 4]]), "P08", obs)
    with pytest.raises(ValueError):
        assign(dict(ch, chapters=ch["chapters"] * 2), "P05", obs)


def test_viewer_handles_transcript_as_inert_data():
    import json

    from jev_frontiercut.story_watch import markup

    payload = {"voice": "</script><script>alert('x')</script> 中文"}
    html = markup(payload)
    assert payload["voice"] not in html
    assert json.loads(html.split('id="archive">')[1].split("</script>")[0]) == payload
    assert "https://" not in html


def test_maximum_supported_roles_matches_enumeration_with_duration_and_position_constraints():
    import math
    from itertools import combinations

    from jev_frontiercut import story_support as support

    def item(t, dt, q, eligible=True):
        votes = {k: dict(yes=float(k == q), no=float(k != q), unclear=0) for k in "abc"}
        votes["story"] = dict(yes=float(eligible), no=float(not eligible), unclear=0)
        return dict(start=t, end=t + dt, scores=votes)

    candidates = [
        item(0, 1.8, "a"),
        item(2, 2.4, "b"),
        item(5, 1.1, "b", False),
        item(7, 1.5, "a"),
        item(9, 1.5, "c"),
        item(11, 1.1, "b"),
    ]
    arc = [("a",), ("b",), ("c",)]
    for cap in range(5, 10):
        got = support.optimum(candidates, arc, cap, minimum=0)
        valid = []
        for a, b, c in combinations(candidates, 3):
            if a["start"] + a["end"] > 0.6 * 12.1 or c["start"] + c["end"] < 1.5 * 12.1:
                continue
            if any(r["scores"]["story"]["no"] for r in (a, b, c)):
                continue
            if sum(math.ceil(r["end"] - r["start"]) for r in (a, b, c)) > cap:
                continue
            valid.append(sum(r["scores"][k]["yes"] for k, r in zip("abc", (a, b, c), strict=True)))
        if valid:
            assert got["confirmed"] == max(valid)
        else:
            assert got is None
    assert support.optimum(candidates, arc, 6, minimum=0)["confirmed"] == 2
    assert support.optimum(candidates, arc, 7, minimum=0)["confirmed"] == 3
    with pytest.raises(ValueError):
        support.optimum(candidates, arc, cap=10, minimum=10)
