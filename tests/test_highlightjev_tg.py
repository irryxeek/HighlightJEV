"""Native TG probabilities, full timeline projection and queue priority on CPU."""

import math
import signal
from types import SimpleNamespace

import pytest

from highlightjev.campaign import read
from highlightjev.contracts import write_json
from highlightjev.tg_pilot import (
    cache_check,
    grounding_question,
    independent_probabilities,
    priority_exclusion,
    project_curve,
)


def test_tg_retains_independent_sigmoids_instead_of_normalizing_qa_options():
    assert independent_probabilities([.8, .9], 2) == [.8, .9]
    assert independent_probabilities([0, 0], 2) == [0, 0]
    assert grounding_question({"key": "qv_test", "query_condition": "The person runs."}) == {
        "id": "qv_test:TG:original_query", "task": "grounding", "query": "The person runs."}


@pytest.mark.parametrize("values,count", [([], 0), ([math.nan], 1), ([1.1], 1), ([-.1], 1), ([.8], 2)])
def test_tg_rejects_nonfinite_or_incomplete_outputs(values, count):
    with pytest.raises(ValueError, match="sigmoid"):
        independent_probabilities(values, count)


def test_temporal_projection_uses_real_pair_cell_overlap_not_display_timestamps():
    result = project_curve([.2, .6, 1.], [[0, .75], [.75, 1.75], [1.75, 3.2]], 4)
    assert len(result) == 2
    assert result[0]["score"] == pytest.approx((.2 * .75 + .6 * 1 + 1 * .25) / 2)
    assert result[1]["score"] == pytest.approx(1)
    assert result[1]["observed_fraction"] == pytest.approx(.6)
    assert result[1]["end"] == 4


@pytest.mark.parametrize("bounds", [[[0, 1], [1.2, 4]], [[0, 2]], [[0, 5]], [[.1, 4]]])
def test_projection_rejects_holes_missing_complete_bins_or_wrong_origin(bounds):
    with pytest.raises(ValueError):
        project_curve([.5] * len(bounds), bounds, 4)


def test_cache_check_preserves_fresh_difference_without_reusing_qa_unknown_semantics():
    result = cache_check([.1, .8], [.1, .8], [.3, .9], {"queries": 2, "misses": 1})
    assert result["cached_gate_passed"]
    assert result["fresh_threshold_025_flips"] == 1
    assert result["fresh_max_abs_error"] == pytest.approx(.2)
    assert not cache_check([.1, .8], [.1, .81], [.3, .9], {"queries": 2, "misses": 1})["cached_gate_passed"]
    assert not cache_check([.1, .8], [.1, .8], [.3, .9], {"queries": 2, "misses": 2})["cached_gate_passed"]


def test_queue_does_not_race_existing_repair_for_first_available_gpu(tmp_path):
    write_json(tmp_path / "status.json", {"phase": "waiting_for_idle_gpu"})
    assert priority_exclusion(tmp_path) is None
    write_json(tmp_path / "launch.json", {"gpu_uuid": "GPU-reserved-by-repair"})
    # The repair's device remains excluded before it has loaded any weights.
    assert priority_exclusion(tmp_path) == {"GPU-reserved-by-repair"}


def test_expired_repair_queue_releases_priority_without_signaling_any_process(tmp_path):
    write_json(tmp_path / "status.json", {"phase": "queue_expired"})
    assert priority_exclusion(tmp_path) == set()


def test_finished_repair_does_not_permanently_reserve_the_now_free_device(tmp_path):
    write_json(tmp_path / "status.json", {"phase": "repair_inference_complete_waiting_for_original_evaluation"})
    write_json(tmp_path / "launch.json", {"gpu_uuid": "GPU-used-by-repair"})
    write_json(tmp_path / "worker_exit.json", {"status": "complete"})
    assert priority_exclusion(tmp_path) == set()


def test_tg_launcher_stops_only_its_own_worker_and_never_restarts(tmp_path, monkeypatch):
    import highlightjev.run as native_runner
    import highlightjev.tg_pilot as runner

    spec = {"max_queue_seconds": 100, "max_worker_seconds": 20, "priority_repair_root": "unused",
            "model": "unused", "min_free_disk_bytes": 1}
    write_json(tmp_path / "model_manifest.json", {})
    write_json(tmp_path / "preparation.json", {})
    monkeypatch.setattr(runner, "verify", lambda root: spec)
    monkeypatch.setattr(runner, "priority_exclusion", lambda root: set())
    monkeypatch.setattr(native_runner, "gpu_status", lambda uuid: {"uuid": uuid})
    monkeypatch.setattr(runner.shutil, "disk_usage", lambda root: SimpleNamespace(free=10**12))
    monkeypatch.setattr(runner.subprocess, "check_output", lambda *args, **kwargs: "idle_GPU\n")
    monkeypatch.setattr(runner.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0))
    clock, spawned, killed = [0.], [], []
    monkeypatch.setattr(runner.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(runner.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))

    class Child:
        pid = 987655

        def poll(self):
            return None

        def wait(self):
            return -9

    def spawn(*args, **kwargs):
        spawned.append(args)
        return Child()

    monkeypatch.setattr(runner.subprocess, "Popen", spawn)
    monkeypatch.setattr(runner.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    runner.queue(tmp_path)
    assert len(spawned) == 1 and killed == [(987655, signal.SIGKILL)]
    receipt = read(tmp_path / "worker_exit.json")
    assert receipt["gpu_seconds"] <= 20 and receipt["status"] == "failed" and receipt["retries"] == 0
    assert read(tmp_path / "status.json")["phase"] == "incomplete"
    with pytest.raises(FileExistsError):
        runner.queue(tmp_path)
