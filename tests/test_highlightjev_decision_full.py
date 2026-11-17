"""Full-timeline, no-rerun and failure-accounting contracts; no inference."""

import copy
import json
from pathlib import Path

import pytest

from highlightjev.contracts import digest
from highlightjev.decision_full import assign_shards, check_scope, dense_from_windows, matched_reuse
from highlightjev.decision_full_eval import account


def full_rows():
    design = Path(__file__).resolve().parents[1] / "docs/artifacts/highlightjev_l1_decision_design_2026-11-16/v1"
    rows = json.loads((design / "fixed_scope.json").read_text())["cases"]
    ws = json.loads((design / "fixed_windows.json").read_text())["windows"]
    return [r | {"annotation_duration": r["duration"], "windows": [w for w in ws if w["case_key"] == r["key"]]} for r in rows]


def test_complete_original_scope_and_deterministic_balancing():
    rows = full_rows()
    check_scope(rows)
    assert sum(len(r["windows"]) for r in rows) == 3459
    a, b = copy.deepcopy(rows), copy.deepcopy(rows)
    assert assign_shards(a) == assign_shards(b)
    assert a == b
    assert sum(assign_shards(rows)) == 61779
    rows[0]["windows"] = rows[0]["windows"][1:]
    with pytest.raises(ValueError):
        check_scope(rows)


def test_duplicate_video_is_rejected():
    rows = full_rows()
    rows[1]["vid"] = rows[0]["vid"]
    with pytest.raises(ValueError, match="Duplicate dataset video"):
        check_scope(rows)


def test_native_projection_preserves_unknown_and_partial_last_window():
    ws = [{"bounds": [0, 2], "fusion": None}, {"bounds": [2, 3], "fusion": 4.0}]
    assert [x["score"] for x in dense_from_windows(ws, 3, 1)] == [-1, -1, 4]
    assert [x["score"] for x in dense_from_windows(ws, 3, 2)] == [-1, 4]
    assert dense_from_windows(ws, 3, 2)[0]["unknown_fraction"] == 1
    with pytest.raises(ValueError):
        dense_from_windows(ws[:1], 3, 1)


def test_reuse_requires_exact_question_and_valid_probs():
    items = [{"question": {"id": "one", "query": "target", "options": ["Yes", "No"]}}]
    assert matched_reuse(items, items, {"one": [.2, .8]}) == {"one": [.2, .8]}
    changed = copy.deepcopy(items)
    changed[0]["question"]["query"] = "another target"
    with pytest.raises(ValueError):
        matched_reuse(changed, items, {"one": [.2, .8]})
    with pytest.raises(ValueError):
        matched_reuse(items, items, {"one": [.2, .9]})


def test_failed_and_unfinished_requests_stay_charged(tmp_path):
    q = {"id": "one", "options": ["Yes", "No"]}
    row = {"attempt": 1, "phase": "conditional_initial", "question": q,
           "question_sha256": digest(q), "input_tokens": 17000, "qa_batch_size": 1}
    p = tmp_path / "requests.jsonl"
    p.write_text(json.dumps(row | {"status": "started"}) + "\n")
    assert account(p)["unfinished"] == 1 and account(p)["logical_input_tokens"] == 17000
    with p.open("a") as f:
        f.write(json.dumps(row | {"status": "failed"}) + "\n")
    assert account(p)["failures"] == 1 and account(p)["attempts"] == 1
    with p.open("a") as f:
        f.write(json.dumps(row | {"status": "started"}) + "\n")
    with pytest.raises(ValueError):
        account(p)
