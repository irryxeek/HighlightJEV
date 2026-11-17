"""CPU guards for independent QA batching and immutable prefix state."""

import json
from types import SimpleNamespace

import pytest
import torch

from highlightjev.batched_qa import compare_outputs, fork_batched_cache, join_independent, length_batches
from highlightjev.fast_l1 import FastLedger, ledger_summary
from highlightjev.optimization_finalize import finalize, sha
from highlightjev.run import BudgetExceeded


def batch(length, video="one"):
    return {"input_ids": torch.arange(length)[None], "mm_token_type_ids": torch.zeros((1, length), dtype=torch.long),
            "attention_mask": torch.ones((1, length), dtype=torch.long), "score_mask": torch.ones((1, 7), dtype=torch.bool),
            "pair_indices": torch.arange(7)[None], "query_indices": torch.tensor([length - 1]),
            "video_grid_thw": torch.tensor([[2, 4, 4]]), "decision_tasks": torch.ones(1, dtype=torch.long),
            "rows": [{"video": video}]}


def test_batches_never_pad_drop_or_duplicate_questions():
    inputs = [batch(n) for n in [10, 12, 10, 10, 12, 15, 10]]
    groups = length_batches(inputs, 3)
    assert sorted(i for group in groups for i in group) == list(range(7))
    assert all(len(group) <= 3 and len({inputs[i]["input_ids"].shape[1] for i in group}) == 1 for group in groups)
    for group in groups:
        combined = join_independent([inputs[i] for i in group])
        for row, i in enumerate(group):
            assert torch.equal(combined["input_ids"][row], inputs[i]["input_ids"][0])
            assert combined["query_indices"][row] == inputs[i]["query_indices"][0]


def test_batch_rejects_cross_video_or_padding():
    with pytest.raises(ValueError, match="equal-length"):
        join_independent([batch(10), batch(11)])
    with pytest.raises(ValueError, match="one video"):
        join_independent([batch(10), batch(10, "other")])


def test_mutable_delta_states_are_independent_of_prefix_and_each_other():
    attention = SimpleNamespace(keys=torch.ones((1, 2, 8, 4)), values=torch.ones((1, 2, 8, 4)))
    linear = SimpleNamespace(conv_states={0: torch.ones((1, 3, 4))},
                             recurrent_states={0: torch.ones((1, 2, 4, 4))}, has_previous_state={0: True})
    original = SimpleNamespace(layers=[attention, linear])
    fork = fork_batched_cache(original, 3)
    assert fork.layers[0].keys.data_ptr() == original.layers[0].keys.data_ptr()
    fork.layers[1].conv_states[0][0] = 7
    fork.layers[1].recurrent_states[0][1] = 9
    assert torch.all(original.layers[1].conv_states[0] == 1)
    assert torch.all(fork.layers[1].conv_states[0][1:] == 1)
    assert torch.all(original.layers[1].recurrent_states[0] == 1)
    assert torch.all(fork.layers[1].recurrent_states[0][0] == 1)


def test_equivalence_gate_checks_unknown_and_choice_even_for_small_probability_delta():
    a = [0, 0, 0, 0, 0, 0.5001, 0.4999]
    b = [0, 0, 0, 0, 0, 0.4999, 0.5001]
    result = compare_outputs([a], [b])
    assert not result["passed"] and result["unknown_flips"] == [0]
    assert compare_outputs([a], [a])["bitwise_equal"]
    with pytest.raises(ValueError):
        compare_outputs([a], [])


class FakePrepared:
    def __init__(self, error=False):
        self.questions = [{"id": f"video:q{i}", "query": "same input", "options": list(range(7))} for i in range(3)]
        self.audits = [{"input_tokens": 10, "prefix_tokens": 8, "suffix_tokens": 2}] * 3
        self.error = error

    def predict(self, indices):
        if self.error:
            raise RuntimeError("batch failed")
        return [[0, 0, 0, 1, 0, 0, 0] for _ in indices]


def test_batch_ledger_reserves_every_question_and_preserves_predecessor_counts(tmp_path):
    path = tmp_path / "requests.jsonl"
    original = FastLedger(path, 3, 30)
    original.call(FakePrepared(), [0])
    original_bytes = path.read_bytes()
    resumed = FastLedger(path, 3, 30)
    resumed.call(FakePrepared(), [1, 2])
    assert path.read_bytes().startswith(original_bytes)
    assert resumed.attempts == resumed.successes == 3 and resumed.tokens == 30
    assert ledger_summary(path)["pending"] == []
    with pytest.raises(BudgetExceeded):
        resumed.call(FakePrepared(), [0])
    assert ledger_summary(path)["attempts"] == 3


def test_failed_batch_is_charged_and_cannot_be_silently_retried(tmp_path):
    path = tmp_path / "requests.jsonl"
    ledger = FastLedger(path, 3, 30)
    with pytest.raises(RuntimeError, match="batch failed"):
        ledger.call(FakePrepared(error=True), [0, 1])
    assert ledger.attempts == 2 and ledger.tokens == 20
    with pytest.raises(ValueError, match="silently retry"):
        FastLedger(path, 3, 30)


def test_finalizer_uses_actual_calls_and_preserves_scientific_result_hash(tmp_path):
    values = {"status.json": {"phase": "complete"},
        "scope.json": {"max_attempts": 100},
        "results.json": {"new_costs": [{"attempts": 90, "logical_input_tokens": 900}],
                         "reused_successes": 10, "input_failures": ["bad_media"]},
        "batch_validation.json": {"diagnostic_attempts": 20, "diagnostic_tokens": 200, "selected_batch_size": 1}}
    for name, value in values.items():
        (tmp_path / name).write_text(json.dumps(value))
    (tmp_path / "REPORT.md").write_text("Original evaluation report\n")
    original = sha(tmp_path / "results.json")
    (tmp_path / "complete.json").write_text(json.dumps({"results_sha256": original,
        "report_sha256": "runner appended a note after evaluator freeze", "gpu_seconds": 10}))
    first = finalize(tmp_path)
    assert first["costs"]["cumulative_actual_excluding_pilot"] == 110
    assert first["costs"]["formal_attempt_limit"] == 100
    assert original == sha(tmp_path / "results.json")
    assert (tmp_path / "complete.json.runner_snapshot").exists()
    assert finalize(tmp_path) == first
