"""Synthetic inputs only. No interview footage, ASR files or labels are required."""

import numpy as np
import pytest
from jev_frontiercut import local_p05 as p05
from jev_frontiercut.local_p05_media import RATE, compare_audio


def test_reference_digest_fails_closed_before_parsing(tmp_path):
    fake = tmp_path / "reference.json"
    fake.write_text("unrelated")
    with pytest.raises(ValueError, match="Reviewed input changed"):
        p05.read_reference(fake, tmp_path / "missing", tmp_path / "missing")


def test_union_counts_shared_and_repeated_evidence_once():
    stats = p05.overlap([[4, 7], [1, 4], [3, 5]], [[0, 2], [0, 2], [4, 5], [7, 9]])
    assert stats == {
        "reference_seconds": 6,
        "selected_seconds": 5,
        "intersection_seconds": 2,
        "union_seconds": 9,
        "reference_coverage": round(2 / 6, 8),
        "selected_coverage": 0.4,
        "iou": round(2 / 9, 8),
        "intersections": [[1, 2], [4, 5]],
    }
    assert p05.overlap([], [])["iou"] is None
    for span in [[1, 0], [-1, 0], [1, 1], [1, float("inf")], [0, float("nan")]]:
        with pytest.raises(ValueError):
            p05.union([span])


def test_titles_advance_playback_and_edge_tokens_need_review():
    cuts = [[i, i + 1] for i in range(6)]
    words = [[i + 0.2, i + 0.9, f" {i}"] for i in range(6)]
    words[1][1] = 2.1
    plan = dict(
        cuts=cuts,
        card_seconds=4,
        seconds=18,
        chapters=[
            dict(id=k, title="?", cuts=cuts[2 * i : 2 * i + 2]) for i, k in enumerate(p05.TOPICS.values())
        ],
    )
    rows = p05.timeline(plan, words)
    assert [r["output"][0] for r in rows] == [0, 4, 5, 6, 10, 11, 12, 16, 17]
    assert rows[2]["edge_tokens"] == rows[4]["edge_tokens"] == [1]
    assert p05.locate(words, [4, 4], rows)["playback"] == [{"topic": "C", "output": [16.2, 16.9]}]
    with pytest.raises(ValueError, match="cut apart"):
        p05.locate(words, [1, 1], rows)
    with pytest.raises(ValueError, match="duration"):
        p05.timeline(dict(plan, seconds=17), words)


def test_meaning_can_survive_elsewhere_and_overlap_does_not_force_credit():
    words = [[2, 3, " elsewhere"]]
    rows = [dict(topic="C", source=[2, 3], output=[9, 10])]
    windows = {k: [[2, 3]] for k in p05.POINTS}
    windows["A1"] = [[0, 1]]
    review = {
        k: dict(status="missing", support=[], context=[[0, 0]], reason="different claim") for k in p05.POINTS
    }
    review["A1"] = dict(status="partial", support=[[0, 0]], context=[], reason="one part")
    review["B2"]["status"] = "unverified"
    result = p05.summarize(windows, words, rows, review)
    assert result["counts"] == dict(retained=0, partial=1, missing=10, unverified=1)
    assert result["time"]["intersection_seconds"] == 1
    assert result["topics"]["A"]["same_chapter"]["intersection_seconds"] == 0
    assert result["points"]["A1"]["time"]["intersection_seconds"] == 0
    assert result["points"]["A2"]["time"]["intersection_seconds"] == 1
    review["B1"]["status"] = "retained"
    with pytest.raises(ValueError, match="without cited speech"):
        p05.summarize(windows, words, rows, review)
    with pytest.raises(ValueError, match="IDs"):
        p05.summarize(windows, words, rows, {})


def test_repair_intro_and_extension_move_the_next_cut_independently():
    def playback(groups):
        chapters = [
            dict(id=key, title="?", cuts=cuts) for key, cuts in zip(p05.TOPICS.values(), groups, strict=True)
        ]
        flat = [cut for group in groups for cut in group]
        plan = dict(cuts=flat, card_seconds=4, seconds=12 + p05.seconds(flat), chapters=chapters)
        return p05.timeline(plan, [[i, i + 1, " x"] for i in range(8)])

    original = playback([[[1, 2]], [[3, 4]], [[5, 6], [7, 8]]])
    repaired = playback([[[0, 1], [1, 2]], [[3, 4]], [[5, 7], [7, 8]]])
    assert repaired[-2]["output"][0] == original[-2]["output"][0] + 1
    assert repaired[-1]["output"][0] == original[-1]["output"][0] + 2
    assert repaired[-2]["transcript"]["tokens"] == [5, 6]


def test_original_audio_mapping_distinguishes_silence_and_drift():
    x = np.tile([0.2, -0.1, -0.2, 0.1], RATE // 4)
    y = np.concatenate((np.zeros(RATE), x * 0.8))
    rows = [dict(output=[0, 1]), dict(output=[1, 2], source=[0, 1])]
    compare_audio(x, y, rows)
    assert rows[0]["interior_peak"] == 0
    assert rows[1]["pcm_cosine"] == 1
    compare_audio(x, np.roll(y, 1), rows)
    assert abs(rows[1]["pcm_cosine"]) < 0.01
    with pytest.raises(ValueError, match="Insufficient"):
        compare_audio(x, y[:-1], rows)
    with pytest.raises(ValueError, match="Cannot verify"):
        compare_audio(x, y * 0, rows)
