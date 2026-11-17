"""Continuation contracts: retain numerical limitations, calls and old predictions."""

import json
import signal

import pytest

from highlightjev.contracts import digest, write_json
from highlightjev.dataset_input import question_items
from highlightjev.prompt_resume import collect_reuse, continuation_gate, save_case


def test_cross_path_flip_is_reported_but_cached_repeat_remains_a_hard_gate():
    cached = [0.21, 0.1, 0.2, 0.19, 0.02, 0.02, 0.26]
    fresh = [0.28, 0.1, 0.2, 0.19, 0.02, 0.02, 0.19]
    check = continuation_gate(cached, cached, fresh, {"misses": 1})
    assert check["cached_gate_passed"] and check["fresh_unknown_flip"]
    assert not check["original_0_01_gate_passed"] and not check["cross_path_equivalence_claimed"]
    assert check["cached_score"] is None and check["fresh_score"] is not None
    assert not continuation_gate(cached, fresh, fresh, {"misses": 1})["cached_gate_passed"]
    assert not continuation_gate(cached, cached, fresh, {"misses": 2})["cached_gate_passed"]


def test_reuse_keeps_old_probabilities_and_charges_interrupted_requests(tmp_path):
    row = {"key": "test", "duration": 3, "query_condition": None}
    items = question_items(row)
    (tmp_path / "inputs/test").mkdir(parents=True)
    write_json(tmp_path / "inputs/test/questions.json", items)
    q = items[0]["question"]
    start = {"attempt": 1, "status": "started", "question": q, "question_sha256": digest(q),
             "phase": "pipeline", "input_tokens": 100}
    probability = [0, 0, 0, 1, 0, 0, 0]
    done = start | {"status": "complete", "probabilities": probability}
    second = start | {"attempt": 2, "question": items[1]["question"],
                      "question_sha256": digest(items[1]["question"])}
    for i in range(4):
        folder = tmp_path / f"shard_{i}"
        folder.mkdir()
        (folder / "requests.jsonl").write_text("" if i else "\n".join(map(json.dumps, [start, done, second])))
    result = collect_reuse(tmp_path, {"cases": [row]})
    assert result["prior_costs"][0] == {"shard": 0, "attempts": 2, "successes": 1,
                                        "unfinished": 1, "logical_input_tokens": 200}
    assert result["cases"]["test"]["formal"] == {q["id"]: probability}
    assert result["cases"]["test"]["new_attempts"] == 6  # Four remaining axes + two QC calls.
    assert result["interrupted_requests_to_retry_once"][0]["attempt"] == 2
    with (tmp_path / "shard_0/requests.jsonl").open("a") as f:
        f.write("\n" + json.dumps(done))
    with pytest.raises(ValueError, match="duplicate successful"):
        collect_reuse(tmp_path, {"cases": [row]})


def test_reused_export_preserves_unknown_and_native_tail(tmp_path):
    row = {"key": "test", "duration": 4, "query_condition": None, "grid_seconds": 2}
    items = question_items(row)
    answers = {x["question"]["id"]: [0, 0, 0, 1, 0, 0, 0] if x["interval"]["start"] == 0
               else [0, 0, 0, 0, 0, 0, 1] for x in items}
    save_case(tmp_path, row, items, answers, {}, len(items))
    cells = json.loads((tmp_path / "dense.json").read_text())
    assert [x["score"] for x in cells] == [3, 1]  # Last 2s = 1s known 3 + 1s U sentinel -1.
    assert cells[-1]["unknown_fraction"] == 0.5
    assert json.loads((tmp_path / "complete.json").read_text())["reused_formal_predictions"] == 10


def test_resume_start_failure_only_cleans_up_its_own_worker(tmp_path, monkeypatch):
    import highlightjev.prompt_resume as runner

    write_json(tmp_path / "preparation.json", {})
    write_json(tmp_path / "reuse.json", {"prior_ledger_sha256": {}})
    monkeypatch.setattr(runner, "verify", lambda root: {"max_seconds_per_worker": 1800})
    checks, killed = [], []

    def check(uuid):
        checks.append(uuid)
        if len(checks) == 6:
            raise RuntimeError("GPU acquired by another job")
        return {"selected_uuid": uuid}

    class Worker:
        pid = 987654

        def poll(self):
            return None

        def wait(self):
            return -9

    monkeypatch.setattr(runner, "gpu_status", check)
    monkeypatch.setattr(runner.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **kw: Worker())
    runner.launch(tmp_path, ["a", "b", "c", "d"])
    assert killed == [(987654, signal.SIGKILL)]
    assert json.loads((tmp_path / "all_workers_exited.json").read_text())["status"] == "stopped"
    assert json.loads((tmp_path / "launch_failure.json").read_text())["started_shards"] == [0]
    with pytest.raises(FileExistsError):
        runner.launch(tmp_path, ["a", "b", "c", "d"])
