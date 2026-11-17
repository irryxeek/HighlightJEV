"""Prompt-only transfer contracts; no video, model weights, or real labels."""

import copy

import pytest

from highlightjev.contracts import DIMENSIONS
from highlightjev.dataset_input import question_items
from highlightjev.package_value_prompts import AXIS_MAPPING, apply_guidance, specification
from highlightjev.prompt_transfer import compare_results, transferred_items


def test_transfer_changes_only_query_suffix_and_preserves_all_targets():
    row = {"key": "qv_example", "duration": 7, "query_condition": "A man catches a ball."}
    original = question_items(row)
    frozen = copy.deepcopy(original)
    new = transferred_items(row, original)
    assert original == frozen and len(new) == 15
    for a, b in zip(original, new, strict=True):
        assert a["interval"] == b["interval"] and a["dimension"] == b["dimension"]
        assert a["question"]["options"] == b["question"]["options"]
        assert a["question"]["id"] == b["question"]["id"]
        assert b["question"]["query"].startswith(a["question"]["query"] + " ")
        assert "A man catches a ball." in b["question"]["query"]
    changed = copy.deepcopy(original)
    changed[0]["interval"]["end"] = 2
    with pytest.raises(ValueError, match="unpaired"):
        transferred_items(row, changed)


def test_visual_and_window_adaptation_does_not_require_full_events_or_invent_audio():
    row = {"key": "mr_example", "duration": 3, "query_condition": None}
    items = transferred_items(row, question_items(row))
    assert set(AXIS_MAPPING) == set(DIMENSIONS)
    assert AXIS_MAPPING["information"] == "informational" and AXIS_MAPPING["affect"] == "affective"
    for item in items:
        q = item["question"]
        assert "window need not contain the entire episode" in q["query"]
        assert "No audio, ASR, or separate OCR cues have been supplied" in q["query"]
        assert "insufficient observation is unknown" in q["query"]
        assert "User request:" not in q["query"]
    assert "M3 query generation" in specification()["not_implemented"]


def test_output_anchors_cannot_be_changed_silently():
    q = question_items({"key": "a", "duration": 3, "query_condition": None})[0]["question"]
    with pytest.raises(ValueError, match="seven-option"):
        apply_guidance(q | {"options": q["options"][:6]}, "outcome")


def test_paired_comparison_keeps_full_denominator_including_declared_failure_zeros():
    original = {"per_case": {}, "summary": {}}
    for ds, n in (("qv", 20), ("mrhisum", 10)):
        original["per_case"][ds] = {str(i): {"L1_4B": {"metric": 10.0}} for i in range(n)}
        original["summary"][ds] = {"L1_4B": {"metric": 10.0}, "REZE_8B": {"metric": 5.0}}
    current = copy.deepcopy(original)
    current["per_case"]["qv"]["0"]["L1_4B"]["metric"] = 0.0
    current["summary"]["qv"]["L1_4B"]["metric"] = 9.5
    paired = compare_results(current, original)["qv"]["paired_M2_M4_minus_baseline"]["metric"]
    assert paired["n"] == 20 and paired["mean_pp"] == -0.5 and paired["worse"] == 1
    del current["per_case"]["qv"]["0"]
    with pytest.raises(ValueError, match="denominator"):
        compare_results(current, original)
