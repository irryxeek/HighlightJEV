"""CPU contracts for full coverage, source grouping and bounded streaming execution."""

import json
import os
import signal
from types import SimpleNamespace

import pytest

from highlightjev.contracts import file_digest, write_json
from highlightjev.dataset_input import question_items
from highlightjev.full_data import balance_cases, validate_reused_questions
from highlightjev.full_eval import paired_cluster_interval, summarize
from highlightjev.full_l1 import prepare_one, release_new_pixels


def test_full_assignment_preserves_both_datasets_without_duplicating_reused_calls():
    qv = [{"key": f"q{i}", "duration": 9, "reuse": None} for i in range(5)]
    mr = [{"key": f"m{i}", "duration": 12, "reuse": "prior" if i == 0 else None} for i in range(6)]
    rows, counts = balance_cases(qv, mr)
    assert len(rows) == 11 and sum(counts) == 5 * 17 + 5 * 22
    assert {r["key"] for r in rows} == {r["key"] for r in qv + mr}
    assert next(r for r in rows if r["key"] == "m0")["new_attempts"] == 0
    assert balance_cases(qv, mr) == (rows, counts)
    assert max(counts) - min(counts) <= 22
    with pytest.raises(ValueError, match="Duplicate"):
        balance_cases(qv, [qv[0]])


def test_pilot_reuse_compares_canonical_json_without_weakening_question_identity():
    row = {"key": "mr_test", "duration": 3, "query_condition": None}
    stored = json.loads(json.dumps(question_items(row)))
    validate_reused_questions(stored, row)
    stored[0]["question"]["query"] += " changed"
    with pytest.raises(ValueError, match="Pilot prompt"):
        validate_reused_questions(stored, row)


def test_cluster_bootstrap_does_not_treat_repeated_queries_as_independent_videos():
    result = paired_cluster_interval([10.0, 10.0, -10.0], ["a", "a", "b"])
    assert result["n_cases"] == 3 and result["n_source_videos"] == 2
    assert result["mean_pp"] == pytest.approx(10 / 3)
    assert result["bootstrap_95ci_pp"] == [-10.0, 10.0]
    assert paired_cluster_interval([0.0], ["only"])["bootstrap_95ci_pp"] == [0.0, 0.0]


def test_summary_does_not_drop_declared_failure_zero():
    rows = [{"key": "ok", "source_video": "a"}, {"key": "failed", "source_video": "b"}]
    data = {"ok": {"L1_4B": {"ap": 100}, "REZE_8B": {"ap": 50}},
            "failed": {"L1_4B": {"ap": 0}, "REZE_8B": {"ap": 50}}}
    assert summarize(data, rows)["metrics"]["L1_4B"]["ap"] == 50
    with pytest.raises(ValueError, match="remove failures"):
        summarize({"ok": data["ok"]}, rows)


def test_cpu_prefetch_records_media_failure_but_never_hides_hash_errors(tmp_path, monkeypatch):
    import highlightjev.full_l1 as runner

    def invalid(*args):
        raise ValueError("Media does not cover the last native annotation cell")

    monkeypatch.setattr(runner, "prepare_case", invalid)
    result = prepare_one(tmp_path, "test")
    assert result["status"] == "input_failure" and result["model_calls"] == 0

    def corrupted(*args):
        raise ValueError("Historical media changed")

    monkeypatch.setattr(runner, "prepare_case", corrupted)
    with pytest.raises(ValueError, match="Historical media"):
        prepare_one(tmp_path, "other")


def scratch_fixture(root):
    inp, output = root / "inputs/test", root / "cases/test"
    inp.mkdir(parents=True)
    output.mkdir(parents=True)
    (inp / "pixels.npy").write_bytes(b"derived tensor")
    (output / "dense.json").write_text("[]")
    write_json(output / "complete.json", {"status": "complete", "files": {"dense.json": file_digest(output / "dense.json")}})
    write_json(inp / "cpu_complete.json", {"files": {"pixels.npy": file_digest(inp / "pixels.npy")}})
    return inp, output


def test_cleanup_only_releases_own_reconstructible_tensor_after_verified_result(tmp_path):
    inp, output = scratch_fixture(tmp_path)
    release_new_pixels(tmp_path, "test")
    assert not (inp / "pixels.npy").exists()
    assert (output / "dense.json").exists() and (inp / "cpu_complete.json").exists()
    assert json.loads((inp / "pixel_release_complete.json").read_text())["released"]


def test_cleanup_refuses_shared_pixels_and_mutated_outputs(tmp_path):
    inp, output = scratch_fixture(tmp_path)
    os.link(inp / "pixels.npy", tmp_path / "original_frozen_array.npy")
    with pytest.raises(ValueError, match="shared"):
        release_new_pixels(tmp_path, "test")
    assert (tmp_path / "original_frozen_array.npy").read_bytes() == b"derived tensor"
    (output / "dense.json").write_text("changed")
    with pytest.raises(ValueError, match="durable verified"):
        release_new_pixels(tmp_path, "test")


def test_launcher_failure_terminates_only_owned_worker_and_no_evaluation(tmp_path, monkeypatch):
    import highlightjev.full_l1 as runner

    spec = {"model": "unused", "max_new_run_bytes": 10**12, "min_free_disk_bytes": 1,
            "max_stall_seconds": 1800, "max_seconds_per_worker": 10000}
    write_json(tmp_path / "model_manifest.json", {})
    write_json(tmp_path / "preparation.json", {})
    monkeypatch.setattr(runner, "verify_frozen", lambda root: spec)
    monkeypatch.setattr(runner.shutil, "disk_usage", lambda root: SimpleNamespace(free=10**12))
    checks, killed = [], []

    def free(uuid):
        checks.append(uuid)
        if len(checks) == 6:
            raise RuntimeError("GPU has another owner's process")
        return {"uuid": uuid}

    class Child:
        pid = 987654

        def poll(self):
            return None

        def wait(self):
            return -9

    monkeypatch.setattr(runner, "gpu_status", free)
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *args, **kwargs: Child())
    monkeypatch.setattr(runner.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    runner.launch(tmp_path, ["a", "b", "c", "d"])
    assert set(killed) == {(987654, signal.SIGKILL)}
    assert json.loads((tmp_path / "all_workers_exited.json").read_text())["status"] == "stopped"
    assert not (tmp_path / "evaluation.log").exists()
    with pytest.raises(FileExistsError):
        runner.launch(tmp_path, ["a", "b", "c", "d"])
