import pytest
from jev_frontiercut import brief_compare as bc
from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest


def test_source_difference_merges_replays_and_preserves_partial_cuts():
    old = [[8, 10], [0, 5], [3, 6]]
    new = [[2, 4], [4, 9]]
    diff = bc._coverage(old, new)
    assert diff["union_seconds"] == 10
    assert diff["shared_intervals"] == [[2, 6], [8, 9]]
    assert diff["shared_seconds"] == 5
    assert diff["lost_intervals"] == [[0, 2], [9, 10]]
    assert diff["lost_seconds"] == 3
    assert diff["gained_intervals"] == [[6, 8]]
    assert diff["gained_seconds"] == 2
    assert diff["source_iou"] == 0.5
    assert bc._coverage([], [])["source_iou"] is None
    assert bc._changed(old, [[0, 5]]) == [[8, 10], [3, 6]]


def test_boundary_word_edges_and_replay():
    words = [[0, 2, "A"], [2, 4, "B"], [2.5, 3.5, "C"]]
    result = bc._structure([[6, 8], [0, 3], [2, 4]], words, 8)
    assert result["internal_boundaries"] == 4
    assert result["split_times"] == [3]
    assert result["word_splits"] == 1
    assert result["repeated_seconds"] == 1
    assert result["out_of_order"] == 1
    assert result["longest_gap_seconds"] == 2


@pytest.mark.parametrize("code, field", [("P01", "kept"), ("P08", "beats")])
def test_raw_ids_before_merge(code, field):
    rows = [dict(start=i, end=i + 1) for i in range(4)]
    plan = {"cuts": [[0, 3.5]], field: [dict(index=1), dict(index=2)]}
    assert bc._selected(code, plan, rows) == [1, 2]
    plan[field][0]["index"] = 3
    with pytest.raises(ValueError, match="outside"):
        bc._selected(code, plan, rows)


def _archive(root, selected, observation="frames"):
    folder = root / "P05"
    asr = dict(words=[[8, 10, "a"]])
    save(root / "words/P05.json", asr)
    meta = dict(id="P05-0001", revision="rev", source="film", asr=digest(asr))
    inputs = dict(
        meta=meta,
        model="v1",
        observations=observation,
        goal=root.name,
        order=["guest0"],
        options=[["yes", "no", "unclear"]],
    )
    save(folder / "inputs.json", inputs)
    rows = [dict(start=i * 96, end=(i + 1) * 96, asr={}) for i in range(4)]
    save(folder / "scores.json", dict(seal=digest(inputs), rows=rows))
    if selected is None:
        plan = dict(cuts=[], status="no_feasible_plan")
    else:
        cuts = [[selected * 96, (selected + 3) * 96]]
        chapter = dict(rows=[[selected, selected + 2]], cuts=cuts)
        plan = dict(chapters=[chapter], cuts=cuts, card_seconds=12)
        path = folder / "submission/result.mp4"
        path.parent.mkdir()
        path.write_bytes(b"test")
        save(
            path.with_suffix(".mp4.json"),
            dict(source_sha256="film", output_sha256=file_digest(path), plan=plan, duration=300),
        )
    save(folder / "plan.json", dict(seal=digest(inputs), decisions=digest(rows), policy="same", plan=plan))
    return root


def test_inclusive_chapter_and_unfilled_plan(tmp_path, monkeypatch):
    monkeypatch.setattr(bc.pilot, "CODES", ["P05"])
    old = _archive(tmp_path / "old", 0)
    new = _archive(tmp_path / "new", 1)
    same = bc.compare(old, old)["P05"]
    assert same["source_iou"] == 1
    assert same["shared_seconds"] == 288
    assert same["old"]["duration_ok"]
    assert same["old"]["duration"] == 300
    diff = bc.compare(old, new)["P05"]
    assert diff["shared_ids"] == [1, 2]
    assert diff["lost_ids"] == [0]
    assert diff["gained_ids"] == [3]
    assert diff["added_cuts"] == [[96, 384]]
    assert diff["removed_cuts"] == [[0, 288]]
    empty = bc.compare(old, _archive(tmp_path / "empty", None))["P05"]
    assert empty["lost_ids"] == [0, 1, 2]
    assert empty["new"]["status"] == "no_feasible_plan"
    assert empty["new"]["duration_ok"] is None
    assert empty["source_iou"] == 0
    assert empty["lost_seconds"] == 288


def test_different_observations_or_tampered_output_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(bc.pilot, "CODES", ["P05"])
    old = _archive(tmp_path / "old", 0)
    new = _archive(tmp_path / "new", 0, observation="changed")
    with pytest.raises(ValueError, match="Unmatched inputs"):
        bc.compare(old, new)
    (old / "P05/submission/result.mp4").write_bytes(b"modified")
    with pytest.raises(ValueError, match="Export"):
        bc.compare(old, old)
