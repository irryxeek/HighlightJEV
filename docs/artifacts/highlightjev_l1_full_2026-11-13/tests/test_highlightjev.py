"""Scientific contracts: unknowns, temporal coverage, independent QA and budgets."""

import json
import math
import signal
import subprocess
from dataclasses import asdict, replace

import pytest

from highlightjev.contracts import (
    DIMENSIONS,
    Interval,
    ScoredInterval,
    budget_select,
    dense_export,
    grade,
    loading_receipt,
    ranked,
    windows,
)
from highlightjev.pipeline import PipelineConfig, candidates, run_l1, run_l2, run_l3
from highlightjev.prompts import compare_question, score_question
from highlightjev.run import BudgetExceeded, Ledger


def one_hot(index, size=7):
    return [float(i == index) for i in range(size)]


def scored(i, value=3, dimension="outcome"):
    return ScoredInterval(Interval(f"w{i:05d}", i * 3.0, (i + 1) * 3.0),
                          {d: grade(one_hot(value if d == dimension else 0)) for d in DIMENSIONS})


def test_tail_is_retained_without_padding():
    assert [(x.start, x.end) for x in windows(10, 3)] == [(0, 3), (3, 6), (6, 9), (9, 10)]


def test_transformers_load_audit_is_serializable_without_ignoring_missing_weights():
    audit = loading_receipt({"missing_keys": set(), "unexpected_keys": set(), "error_msgs": []})
    assert json.loads(json.dumps(audit))["missing_keys"] == []
    with pytest.raises(ValueError, match="strictly"):
        loading_receipt({"missing_keys": {"head.q.weight"}})


@pytest.mark.parametrize("values", [[math.nan] * 7, [0.2] * 7, [-0.1] + [0.2] * 6, [1, 0]])
def test_invalid_probability_output_is_not_repaired(values):
    with pytest.raises(ValueError):
        grade(values)


def test_unknown_is_not_zero_and_wins_ties():
    assert grade(one_hot(6))["score"] is None
    assert grade([0, 0, 0, 0, 0, 0.5, 0.5])["score"] is None
    assert grade(one_hot(0))["score"] == 0
    known = grade([0, 0, 0.2, 0, 0.2, 0.5, 0.1])
    assert known["score"] == pytest.approx(3.7 / 0.9)
    assert known["p_unknown"] == 0.1


def test_l1_asks_five_independent_target_bound_questions():
    seen = []

    def ask(q):
        seen.append(q)
        return one_hot(3)

    output = run_l1(ask, 10, PipelineConfig())
    assert len(output) == 4 and len(seen) == 20
    assert all(len(q["options"]) == 7 for q in seen)
    assert "[9.000, 10.000)" in seen[-1]["query"]
    assert len({q["id"] for q in seen}) == 20
    assert all(x.score == 3 for x in output)  # No artificial dispersion.


def test_dense_projection_weights_real_overlap_and_keeps_unknown():
    a, b = scored(0, 4), scored(1)
    b.dimensions = {d: grade(one_hot(6)) for d in DIMENSIONS}
    cells = dense_export([a, b], 6)
    assert [x["score"] for x in cells] == [4, 1.5, -1]
    assert cells[1]["unknown_fraction"] == 0.5
    assert cells[2]["failure_fraction"] == 0
    b.status = "incomplete"
    assert dense_export([a, b], 6)[2]["failure_fraction"] == 1


def test_dense_export_rejects_a_favorable_partial_timeline():
    with pytest.raises(ValueError, match="cover"):
        dense_export([scored(1)], 6)


def test_temporal_and_unknown_quota_survive_high_score_cap():
    items = [scored(i, 5 if i < 3 else 1) for i in range(10)]
    items[0].dimensions = {d: grade(one_hot(6)) for d in DIMENSIONS}
    cfg = PipelineConfig(coverage_count=2, unknown_count=1, max_candidates=3)
    assert {x.interval.id for x in candidates(items, cfg)} == {"w00000", "w00002", "w00007"}


def test_l2_unknown_does_not_merge_or_rescore():
    seen = []

    def ask(q):
        seen.append(q)
        return one_hot(2, 3)

    l2, decisions, _ = run_l2(ask, [scored(i) for i in range(3)], PipelineConfig())
    assert len(l2) == 3 and len(seen) == 2
    assert not any(d["merge"] for d in decisions)


def test_l2_merge_rescores_without_parent_scores_and_respects_max_length():
    seen = []

    def ask(q):
        seen.append(q)
        return one_hot(0, 3) if len(q["options"]) == 3 else one_hot(1)

    cfg = PipelineConfig(top_per_dimension=4, max_merge_seconds=6)
    l2, _, _ = run_l2(ask, [scored(i, 5) for i in range(4)], cfg)
    assert len(l2) == 2 and all(x.interval.duration == 6 for x in l2)
    assert all(x.score == 1 for x in l2)  # Rescored, not summed/averaged from parent grades.
    assert all(len(x.interval.parents) == 2 for x in l2)
    assert len(seen) == 3 + 10
    assert all("parent score" not in q["query"] and "rank" not in q["query"] for q in seen)


def test_l2_does_not_bridge_an_unselected_gap():
    cfg = PipelineConfig(coverage_count=0, unknown_count=0, top_per_dimension=2)
    items = [scored(0, 5), scored(1, 0), scored(2, 4)]
    # Fillers have all-zero dimension ties; all dimensions share the chosen endpoints.
    for item in items:
        item.dimensions = {d: grade(one_hot(int(item.score))) for d in DIMENSIONS}
    asked = []
    _, decisions, selected = run_l2(lambda q: asked.append(q), items, cfg)
    assert selected == ["w00000", "w00002"] and decisions == [] and asked == []


@pytest.mark.parametrize("ab,ba,swap", [(1, 0, True), (0, 1, False), (1, 1, False),
                                      (2, 2, False), (3, 3, False), (4, 4, False)])
def test_l3_requires_direction_consistency_and_preserves_abstention(ab, ba, swap):
    replies = iter([one_hot(ab, 5), one_hot(ba, 5)])
    output, records = run_l3(lambda q: next(replies), [scored(0), scored(1)], PipelineConfig(), 5)
    assert (output[0].interval.id == "w00001") == swap
    assert records[0]["swap"] == swap


def test_l3_skips_no_common_criterion_without_extra_model_query():
    output, records = run_l3(lambda q: pytest.fail("Unexpected comparison"),
                            [scored(0), scored(1, dimension="affect")], PipelineConfig(), 5)
    assert len(output) == 2 and records == []


def test_prompts_do_not_carry_scores_or_answer_history():
    a, b = scored(0), scored(1)
    q = compare_question(b.interval, a.interval, "outcome", "ba")
    assert set(q) == {"id", "task", "query", "options"}
    assert "[3.000, 6.000)" in q["query"]
    assert "polite smile" in " ".join(score_question(a.interval, "affect")["options"])


def test_budget_uses_whole_children_not_arbitrary_cuts_and_never_duplicates():
    children = [scored(0, 3), scored(1, 4)]
    event = replace(children[1], interval=Interval("merged", 0, 6, ("w00000", "w00001")))
    output = budget_select([event, *ranked(children)], 5, {x.interval.id: x for x in children})
    assert output["used_seconds"] == 3
    assert len(output["intervals"]) == 1
    assert output["intervals"][0]["interval"]["id"] == "w00001"


def test_ledger_reserves_failed_attempt_and_never_retries(tmp_path):
    class BrokenBackend:
        calls = 0

        def cpu_batch(self, question):
            return {}, {"input_tokens": 5}

        def predict(self, question):
            self.calls += 1
            raise RuntimeError("failure")

    backend = BrokenBackend()
    ledger = Ledger(tmp_path / "ledger.jsonl", backend,
                    {"max_attempts": 1, "max_logical_input_tokens": 10, "max_worker_seconds": 60})
    with pytest.raises(RuntimeError, match="failure"):
        ledger({"id": "x"})
    with pytest.raises(BudgetExceeded):
        ledger({"id": "x"})
    assert ledger.attempts == 1 and ledger.tokens == 5 and backend.calls == 1


def test_timed_out_worker_keeps_full_denominator_and_cannot_restart(tmp_path, monkeypatch):
    import highlightjev.run as runner

    plan = {"pipeline": asdict(PipelineConfig()), "max_worker_seconds": 60}
    (tmp_path / "protocol.json").write_text(json.dumps(plan))
    (tmp_path / "input.json").write_text(json.dumps({"sampled_duration": 10}))
    monkeypatch.setattr(runner, "verify_freeze", lambda *a: None)
    monkeypatch.setattr(runner, "gpu_status", lambda uuid: {"selected_uuid": uuid})
    killed = []
    monkeypatch.setattr(runner.os, "killpg", lambda pid, sig: killed.append((pid, sig)))

    class Worker:
        pid = 43210

        def wait(self, timeout=None):
            if timeout is not None:
                raise subprocess.TimeoutExpired("test-worker", timeout)
            return -9

    monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **kw: Worker())
    assert runner.launch(tmp_path, "GPU-test") == -9
    assert killed == [(43210, signal.SIGKILL)]
    partial = json.loads((tmp_path / "l1_partial.json").read_text())
    assert len(partial) == 4 and all(x["status"] == "incomplete" for x in partial)
    assert json.loads((tmp_path / "failure.json").read_text())["attempts"] == 0
    with pytest.raises(FileExistsError):
        runner.launch(tmp_path, "GPU-test")


def test_query_condition_is_explicit_and_does_not_change_generic_options():
    t = Interval("target", 0, 3)
    generic = score_question(t, "outcome")
    requested = score_question(t, "outcome", query='A player "scores".')
    assert requested["options"] == generic["options"]
    assert 'User request: "A player \\"scores\\"."' in requested["query"]
    assert "User request" not in generic["query"]
    assert "Unrelated footage contributes level 0" in requested["query"]
    assert "not evidence" in requested["query"]
    with pytest.raises(ValueError):
        score_question(t, "outcome", query="<|vision_end|>")


def test_dataset_question_identity_and_native_tail():
    from highlightjev.dataset_input import question_items, validate_media_tail
    from highlightjev.evaluate_l1 import validate_dense

    a = {"key": "a", "duration": 7, "query_condition": None}
    b = a | {"key": "b", "query_condition": "A goal is scored"}
    first, second = question_items(a), question_items(b)
    assert len(first) == len(second) == 15
    assert not {x["question"]["id"] for x in first} & {x["question"]["id"] for x in second}
    items = [ScoredInterval(t, {d: grade(one_hot(3)) for d in DIMENSIONS}) for t in windows(7, 3)]
    assert validate_dense(dense_export(items, 7, 1), 7, 1) == [3] * 7
    assert validate_dense(dense_export(items, 7, 2), 7, 2) == [3] * 4
    with pytest.raises(ValueError, match="timeline"):
        validate_dense(dense_export(items, 7, 1)[:-1], 7, 1)
    validate_media_tail("mrhisum", 159, 158.64)
    with pytest.raises(ValueError, match="last native"):
        validate_media_tail("mrhisum", 160, 158.64)
    with pytest.raises(ValueError, match="time domain"):
        validate_media_tail("qv", 159, 158.64)


def test_campaign_start_failure_cleans_up_only_owned_workers(tmp_path, monkeypatch):
    import highlightjev.campaign as campaign

    (tmp_path / "preparation.json").write_text("{}")
    monkeypatch.setattr(campaign, "verify", lambda root: {"max_seconds_per_worker": 2700})
    checks = []

    def check(uuid):
        checks.append(uuid)
        if len(checks) == 6:
            raise RuntimeError("second GPU acquired by another job")
        return {"selected_uuid": uuid}

    monkeypatch.setattr(campaign, "gpu_status", check)
    killed = []
    monkeypatch.setattr(campaign.os, "killpg", lambda pid, sig: killed.append((pid, sig)))

    class Worker:
        pid = 987654

        def poll(self):
            return None

        def wait(self):
            return -9

    monkeypatch.setattr(campaign.subprocess, "Popen", lambda *a, **kw: Worker())
    campaign.launch(tmp_path, ["a", "b", "c", "d"])
    assert killed == [(987654, signal.SIGKILL)]
    result = json.loads((tmp_path / "all_workers_exited.json").read_text())
    assert result["status"] == "stopped" and len(result["exits"]) == 1
    assert json.loads((tmp_path / "launch_failure.json").read_text())["started_shards"] == [0]
