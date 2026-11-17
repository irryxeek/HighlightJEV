"""CPU fixtures for interrupted accounting and PID reuse; never start workers."""

import json
import os
from pathlib import Path

import pytest

from highlightjev.audit_io import ledger_rows
from highlightjev.contracts import file_digest
from highlightjev.event_rank_full_analysis import account_ledgers
from highlightjev.process_guard import process_identity, worker_is_alive


def fake_process(root, argv, *, ticks=1234, state="S"):
    pid = 29312
    directory = root / str(pid)
    directory.mkdir(parents=True, exist_ok=True)
    fields = [state] + ["0"] * 19
    fields[19] = str(ticks)
    (directory / "stat").write_text(f"{pid} (python (worker)) " + " ".join(fields))
    (directory / "cmdline").write_bytes(b"\0".join(os.fsencode(a) for a in argv) + b"\0")
    boot = root / "sys/kernel/random/boot_id"
    boot.parent.mkdir(parents=True, exist_ok=True)
    boot.write_text("fixture-boot")
    return {"worker_pid": pid}


def command(run, role="worker"):
    return ["python", "-m", "highlightjev.tg_value_pilot", role, "--root", str(run), "--shard", "0"]


def test_legacy_receipt_does_not_confuse_vscode_pid_reuse_with_a_live_worker(tmp_path):
    run = tmp_path / "run"
    receipt = fake_process(tmp_path / "proc", ["/vscode/python-env-tools/bin/pet", "server"])
    original = dict(receipt)
    assert not worker_is_alive(run, receipt, tmp_path / "proc")
    assert receipt == original


@pytest.mark.parametrize("kind", ["same_run", "other_run", "similar_prefix", "evaluator", "shell"])
def test_legacy_worker_requires_exact_run_and_role(tmp_path, kind):
    run = tmp_path / "run"
    argv = {"same_run": command(run), "other_run": command(tmp_path / "other"),
            "similar_prefix": command(tmp_path / "run-extra"), "evaluator": command(run, "evaluate"),
            "shell": ["bash", "-c", " ".join(command(run))]}[kind]
    receipt = fake_process(tmp_path / "proc", argv)
    assert worker_is_alive(run, receipt, tmp_path / "proc") == (kind == "same_run")


def test_start_ticks_and_boot_identity_detect_reuse_even_if_pid_survives(tmp_path):
    proc, run = tmp_path / "proc", tmp_path / "run"
    receipt = fake_process(proc, command(run))
    receipt["worker_identity"] = process_identity(receipt["worker_pid"], proc)
    # The same process remains a blocker even if it has exec'd another command.
    fake_process(proc, ["python", "child.py"])
    assert worker_is_alive(run, receipt, proc)
    fake_process(proc, ["python", "child.py"], ticks=5678)
    assert not worker_is_alive(run, receipt, proc)
    fake_process(proc, command(run), ticks=5678)
    assert worker_is_alive(run, receipt, proc)  # A new same-run worker still blocks evaluation.
    fake_process(proc, ["python", "child.py"])
    (proc / "sys/kernel/random/boot_id").write_text("another-boot")
    assert not worker_is_alive(run, receipt, proc)


@pytest.mark.parametrize("state", ["Z", "X"])
def test_dead_workers_do_not_block_evaluation(tmp_path, state):
    proc, run = tmp_path / "proc", tmp_path / "run"
    receipt = fake_process(proc, command(run), state=state)
    assert not worker_is_alive(run, receipt, proc)
    assert not worker_is_alive(run, {"worker_pid": 99999}, proc)


def test_smoke_worker_prepared_flag_is_supported(tmp_path):
    proc, run = tmp_path / "proc", tmp_path / "run"
    receipt = fake_process(proc, ["python", "-m", "highlightjev.run", f"--prepared={run}", "--worker"])
    assert worker_is_alive(run, receipt, proc)


@pytest.mark.parametrize("same_directory", [True, False])
def test_relative_worker_directory_uses_the_worker_cwd(tmp_path, same_directory):
    proc, run = tmp_path / "proc", tmp_path / "run"
    receipt = fake_process(proc, command("run"))
    cwd = tmp_path if same_directory else tmp_path / "elsewhere"
    cwd.mkdir(exist_ok=True)
    (proc / str(receipt["worker_pid"]) / "cwd").symlink_to(cwd)
    assert worker_is_alive(run, receipt, proc) == same_directory


def test_unreadable_live_process_is_not_silently_treated_as_exited(tmp_path, monkeypatch):
    proc, run = tmp_path / "proc", tmp_path / "run"
    receipt = fake_process(proc, command(run))
    read_bytes = Path.read_bytes

    def denied(path):
        if path.name == "cmdline":
            raise PermissionError("fixture")
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", denied)
    with pytest.raises(RuntimeError, match="verify worker"):
        worker_is_alive(run, receipt, proc)


def test_pilot_evaluation_reaches_next_check_after_unrelated_pid_reuse(tmp_path, monkeypatch):
    import highlightjev.tg_value_pilot as module

    run, proc = tmp_path / "run", tmp_path / "proc"
    run.mkdir()
    receipt = fake_process(proc, ["pet", "server"])
    (run / "all_workers_exited.json").write_text(json.dumps({"exits": {"0": receipt}}))
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "")
    monkeypatch.setattr(module, "verify", lambda root: {})
    monkeypatch.setattr(module, "worker_is_alive", lambda root, entry: worker_is_alive(root, entry, proc))

    def next_check(root):
        raise LookupError("Reached prediction checks without running evaluation")

    monkeypatch.setattr(module.tg_full, "verify_prior", next_check)
    with pytest.raises(LookupError, match="Reached prediction"):
        module.evaluate(run)
    fake_process(proc, command(run))
    with pytest.raises(ValueError, match="workers exit"):
        module.evaluate(run)


def ledger(tmp_path, ending):
    path = tmp_path / "shard_0/requests.jsonl"
    path.parent.mkdir()
    start = {"status": "started", "attempt": 1, "question": {"id": "qv_1:merge:a:b"},
             "phase": "event_merge", "input_tokens": 42}
    path.write_bytes(json.dumps(start).encode() + b"\n" + ending(start))
    return path


def accounting(root, complete=False):
    return account_ledgers(root, [{"key": "qv_1", "reuse_event": False}],
                           {"qv_1:merge:a:b": "event_merge"}, complete)


def test_torn_completion_retains_charged_request_and_original_bytes(tmp_path):
    path = ledger(tmp_path, lambda _: b'{"status":"comp')
    before = path.read_bytes()
    counts, phases, tokens, hashes, torn = accounting(tmp_path)
    assert counts == {"started": 1} and phases == {"event_merge": 1}
    assert tokens == 42 and counts["started"] - counts["complete"] - counts["failed"] == 1
    assert torn[0]["line"] == 2 and hashes[str(path)] == file_digest(path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("tail", [b'{"broken":\n', b'{"broken":\n{}\n', b'[]\n'])
def test_interrupted_recovery_never_hides_interior_or_complete_line_corruption(tmp_path, tail):
    path = ledger(tmp_path, lambda _: tail)
    before = path.read_bytes()
    with pytest.raises(ValueError):
        accounting(tmp_path)
    assert path.read_bytes() == before


def test_valid_final_record_without_newline_remains_a_real_success(tmp_path):
    ledger(tmp_path, lambda start: json.dumps(start | {"status": "complete"}).encode())
    counts, _, tokens, _, torn = accounting(tmp_path, complete=True)
    assert counts == {"started": 1, "complete": 1} and tokens == 42 and torn == []


def test_duplicate_completion_cannot_inflate_successes(tmp_path):
    ledger(tmp_path, lambda start: (json.dumps(start | {"status": "complete"}) + "\n").encode() * 2)
    with pytest.raises(ValueError, match="repeated completion"):
        accounting(tmp_path)


def test_changed_terminal_input_cannot_change_reserved_tokens(tmp_path):
    ledger(tmp_path, lambda start: json.dumps(start | {"status": "failed", "input_tokens": 0}).encode())
    with pytest.raises(ValueError, match="changes charged input"):
        accounting(tmp_path)


def test_shared_parser_preserves_existing_import_and_rejects_invalid_utf8_interior(tmp_path):
    from highlightjev.event_context_analysis import ledger_rows as existing_parser

    assert existing_parser is ledger_rows
    path = tmp_path / "ledger.jsonl"
    path.write_bytes(b'{}\n{"text":"\xe4\xb8')
    assert ledger_rows(path)[1]["line"] == 2
    path.write_bytes(b'\xe4\xb8\n{}\n')
    with pytest.raises(ValueError, match="malformed ledger"):
        ledger_rows(path)
