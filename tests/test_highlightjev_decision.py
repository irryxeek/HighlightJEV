"""Contracts for conditional 0--4 QA, independent option batches and fixed pilot scope."""

import json
from pathlib import Path

import pytest
import torch

from highlightjev.batched_decision_qa import decision_batches, join_decisions
from highlightjev.batched_qa import join_independent
from highlightjev.contracts import grade
from highlightjev.decision_prompts import questions
from highlightjev.decision_types import (
    binary,
    compare_decision_outputs,
    interpret_dimension,
    interpret_window,
    mean_known,
    primary_type,
    required_followups,
    route_dimension,
    score4,
)

DESIGN = Path(__file__).resolve().parents[1] / "docs/artifacts/highlightjev_l1_decision_design_2026-11-16/v1"


def sample(dataset="mrhisum"):
    scope = json.loads((DESIGN / "fixed_scope.json").read_text())
    selection = next(s for s in scope["functional_selection"] if s["dataset"] == dataset)
    row = next(r for r in scope["cases"] if r["key"] == selection["case_key"])
    windows = [w for w in json.loads((DESIGN / "fixed_windows.json").read_text())["windows"]
               if w["window_id"] in selection["window_ids"]]
    templates = json.loads((DESIGN / "prompt_templates.json").read_text())
    return row, windows, questions(row, windows, templates)


def batch(n, length=20, video="one"):
    return {"input_ids": torch.arange(length)[None], "score_mask": torch.ones(1,n,dtype=torch.bool),
            "decision_tasks": torch.ones(1,dtype=torch.long), "rows":[{"video":video}],
            "pair_indices":torch.arange(n)[None], "query_indices":torch.tensor([length-1])}


def test_real_zero_to_four_scale_and_unknown_tie():
    assert score4([.05,.1,.25,.4,.15,.05])["score"] == pytest.approx(2.4/.95)
    assert score4([0,0,0,0,.5,.5])["score"] is None
    assert score4([0,0,0,0,1,0])["score"] == 4
    assert grade([0,0,0,0,0,1,0])["score"] == 5
    with pytest.raises(ValueError):
        score4([0,0,0,0,0,1,0])


@pytest.mark.parametrize("p,state", [([.7,.3],"yes"),([.3,.7],"no"),([.49,.51],"unresolved")])
def test_binary_threshold_is_not_argmax(p,state):
    assert binary(p)["state"] == state


def test_negative_gate_has_no_fake_score_or_sufficiency_and_respects_input_gap():
    result=interpret_dimension([.05,.95],None,None,"affect",4,True)
    assert result["fusion_value"] == 0 and result["score_origin"] == "presence_gate"
    assert result["grade"] is None and result["sufficiency"] is None
    assert interpret_dimension([.05,.95],None,None,"affect",1,True)["fusion_value"] is None
    assert route_dimension([.49,.51],"affect",4) == "continue"
    assert route_dimension([.05,.95],"information",1) == "skipped_negative"
    assert mean_known([0.0,4.0,None]) == 2.0


def test_presence_and_score_conflict_and_insufficient_evidence():
    result=interpret_dimension([.95,.05],[.9,.1],[.9,.025,.025,.025,.025,0],"outcome",4,False)
    assert result["conflict"] and result["fusion_value"] is None
    result=interpret_dimension([.95,.05],[.1,.9],[0,0,0,.8,.1,.1],"outcome",4,False)
    assert not result["conflict"] and result["status"] == "unknown"


def test_primary_type_does_not_force_a_winner():
    assert primary_type([.5,.5,0,0,0,0,0,0])["type"] == "unresolved"
    assert primary_type([0,0,0,0,0,0,.9,.1])["type"] == "no_clear_value"


@pytest.mark.parametrize("dataset,count",[("qv",57),("mrhisum",51)])
def test_frozen_six_window_question_compilation(dataset,count):
    row, windows, items=sample(dataset)
    assert len(items)==count and len({i["question"]["id"] for i in items})==count
    assert {len(i["question"]["options"]) for i in items}=={2,6,8}
    assert all(json.dumps(row["query"],ensure_ascii=False) in i["question"]["query"] for i in items)
    assert len(windows)==3


def test_conditional_schedule_uses_only_presence_and_is_shadow_independent():
    row,windows,items=sample()
    answers={i["question"]["id"]: ([.1,.9] if i["business_type"]=="noul" else [0,0,0,0,0,0,1,0])
             for i in items if i["family"] not in {"sufficient","score"}}
    required,skipped=required_followups(items,answers,windows)
    assert not required and len(skipped)==30
    before=interpret_window(items,answers,windows[0],row["dataset"],True)
    assert before["fusion"]==0 and len(before["known_dimensions"])==5
    for i in skipped:
        item=items[i]
        answers[item["question"]["id"]]=[.9,.1] if item["family"]=="sufficient" else [0,0,0,0,1,0]
    assert interpret_window(items,answers,windows[0],row["dataset"],True)==before
    full=interpret_window(items,answers,windows[0],row["dataset"])
    assert full["A_score_only"]==4 and full["fusion"] is None


@pytest.mark.parametrize("n",[2,6,8])
def test_batch_retains_each_independent_question(n):
    rows=[batch(n),batch(n)]
    out=join_decisions(rows)
    assert out["score_mask"].shape==(2,n)
    assert torch.equal(out["input_ids"][0],rows[0]["input_ids"][0])
    assert torch.equal(out["pair_indices"][1],rows[1]["pair_indices"][0])


def test_buckets_reject_mixed_options_cross_video_padding_and_leave_old_seven_intact():
    rows=[batch(2),batch(6),batch(2),batch(8),batch(8,21),batch(6)]
    groups=decision_batches(rows,2)
    assert sorted(i for g in groups for i in g)==list(range(6))
    assert all(len({rows[i]["score_mask"].shape[1] for i in g})==1 for g in groups)
    for g in groups:
        join_decisions([rows[i] for i in g])
    for other in [batch(6),batch(2,21),batch(2,video="other")]:
        with pytest.raises(ValueError):
            join_decisions([batch(2),other])
    with pytest.raises(ValueError):
        join_decisions([batch(7)])
    assert join_independent([batch(7),batch(7)])["score_mask"].shape==(2,7)


def test_tiny_probability_change_can_still_fail_decision_equivalence():
    item={"business_type":"noul","question":{"id":"q","options":["Yes.","No."]}}
    result=compare_decision_outputs([item],{"q":[.6999,.3001]},{"q":[.7001,.2999]})
    assert result["max_probability_error"]<1e-3 and not result["passed"]
    assert result["decision_flips"]==["q"]
