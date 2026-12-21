import csv
import json

import pytest
from jev_frontiercut import local_p01_arms as arms
from jev_frontiercut import local_p01_reference as ref
from jev_frontiercut import local_p01_summary as report
from jev_frontiercut import p01_edit

YES = {"yes": 0.45, "no": 0.35, "unclear": 0.2}
TIE = {"yes": 0.45, "no": 0.45, "unclear": 0.1}


def windows():
    return [
        dict(start=i * 5, end=(i + 1) * 5, scores=dict.fromkeys(["rim", "made", "live", "edit"], YES))
        for i in range(5)
    ]


def test_last_question_vs_conjunction():
    rows = windows()
    rows[2]["scores"]["live"] = TIE
    rows[4]["scores"]["edit"] = TIE
    assert arms.selected(rows, True) == [0, 1, 2, 3]
    assert arms.selected(rows) == [0, 1, 3]
    assert (
        arms.plan(rows, arms.selected(rows))["cuts"] == p01_edit.pick(rows)["cuts"] == [[0, 11.5], [12, 21.5]]
    )


def test_same_prompt_and_permutation():
    auto = {"edit": ("auto", YES)}
    goal, qs = arms.arm_spec("auto_single", "gen", auto)
    assert (goal, qs) == ("gen", auto)
    goal, qs = arms.arm_spec("manual_single", "gen", auto)
    assert goal == p01_edit.GOAL
    assert qs == {"edit": p01_edit.questions()["edit"]}
    goal, qs = arms.arm_spec("manual_plain", "gen", auto)
    assert goal == p01_edit.GOAL
    assert list(qs) == list(p01_edit.questions())
    for label, (q, opts) in qs.items():
        assert q == p01_edit.questions()[label][0]
        assert list(opts) == list(p01_edit.questions()[label][1])


@pytest.mark.parametrize("v", [{}, {"yes": 0.3, "no": 0.3, "unclear": 0.3}, {**YES, "no": float("nan")}])
def test_bad_vector(v):
    with pytest.raises(ValueError):
        arms.allow(v)


def test_fixed_k_and_tie_break():
    assert arms.rank_indices([0.4, 0.4, 0, 1], 2) == [0, 3]
    assert arms.rank_indices([0.4], 0) == []
    assert arms.plan(windows(), []) == dict(kept=[], cuts=[], seconds=0)
    assert arms.plan(windows(), [4])["cuts"] == [[17, 25]]
    for ids in [[0, 0], [5], [2, 1], [-2]]:
        with pytest.raises(ValueError):
            arms.plan(windows(), ids)
    with pytest.raises(ValueError):
        arms.rank_indices([float("nan")], 1)


OBS = [[2, 8, 6], [12, 9, 8], [28, 11, 8]]
LOG = [
    dict(key=1, side="NY", kind="in", points=2, start_s=4, action_s=6, end_s=7),
    dict(key=1, side="LA", kind="FT", points=1),
    dict(key=2, side="LA", kind="border", points=2, start_s=17, action_s=19, end_s=22),
]


def test_frozen_reference(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"synthetic fixture")
    (tmp_path / "snapshots.txt").write_text("2 8 6\n12 9 8\n28 11 8\n")
    with (tmp_path / "ledger.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(LOG[0]))
        writer.writeheader()
        writer.writerows(LOG)
    stamp, manifest = ref.freeze(tmp_path, source)
    assert stamp["official"] is False
    assert [manifest[k]["n"] for k in ("strict", "inclusive", "wider", "narrower")] == [1, 2, 1, 1]
    events = json.loads((tmp_path / "wider.json").read_text())["events"]
    assert (events[0]["start_s"], events[0]["end_s"]) == (3.5, 7.5)
    with pytest.raises(FileExistsError):
        ref.freeze(tmp_path, source)


@pytest.mark.parametrize(
    "patch", [dict(key=2), dict(side="LA"), dict(kind="check"), dict(action_s=14), dict(end_s=float("nan"))]
)
def test_reference_rejects_bad_assignment(patch):
    with pytest.raises(ValueError):
        ref.reconcile(OBS, [{**LOG[0], **patch}, *LOG[1:]])


def test_scoring_receipts_must_match_the_frozen_events():
    labels = {"events": [{"id": "A", "start_s": 4, "action_s": 6, "end_s": 7}]}
    event = {"id": "A", "source_window": [4, 6, 7], "coverage": 0.8, "missing": False}
    result = {"events": [event], "metrics": {"event_count": 1, "passed_events_ge_08": 1}}
    assert report.checked_events(result, labels) == ["A"]
    for edit in ({"coverage": 0.79}, {"missing": True}, {"id": "B"}, {"source_window": [4, 5, 7]}):
        with pytest.raises(ValueError):
            report.checked_events({**result, "events": [{**event, **edit}]}, labels)
