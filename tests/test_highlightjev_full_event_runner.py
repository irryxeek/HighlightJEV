"""Bounded runner checks, including an isolated CPU-only old-run read guard."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from highlightjev.campaign import read
from highlightjev.full_event_experiment import REFERENCE, check_plan, checked_cache, freeze, scope_rows

ROOT = Path("/ssd/linyifei/highlightjev/runs/full_event_first_qv20_mr20_20261117_v1")


def test_scope_has_no_old_prediction_location_and_exact_independent_caps():
    rows = scope_rows(read(REFERENCE / "scope.json"))
    assert len(rows) == 40
    assert sum(r["max_attempts"] for r in rows) == 36772
    assert sum(r["score_calls"] for r in rows) == 11545
    assert all(
        not {"qa_source", "qa_input_source", "event_source", "historical_prediction"} & set(r) for r in rows
    )
    spec = read(ROOT / "scope.json")
    check_plan(spec)
    spec["max_attempts"] += 1
    with pytest.raises(ValueError, match="independent limits"):
        check_plan(spec)


def test_immediate_stage_cache_failure():
    assert checked_cache({"queries": 0, "misses": 0, "hits": 0}, 0)["queries"] == 0
    assert checked_cache({"queries": 5, "misses": 1, "hits": 4}, 5)["queries"] == 5
    with pytest.raises(ValueError, match="Cached stage"):
        checked_cache({"queries": 5, "misses": 2, "hits": 3}, 5)


def test_failed_preflight_never_freezes(tmp_path, monkeypatch):
    from highlightjev.contracts import write_json

    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "")
    write_json(tmp_path / "preflight.json", {"passed": True, "cases": []})
    write_json(tmp_path / "cpu_review.json", {"passed": True, "checked_sources": {}})
    write_json(tmp_path / "cpu_contracts.json", {"status": "failed"})
    with pytest.raises(ValueError, match="did not pass"):
        freeze(tmp_path)
    assert not (tmp_path / "source_snapshot").exists()


def test_worker_read_guard_in_fresh_cpu_process():
    code = """
from pathlib import Path
from highlightjev.full_event_experiment import install_worker_read_guard, REFERENCE
from highlightjev.campaign import read
r=Path('/ssd/linyifei/highlightjev/runs/full_event_first_qv20_mr20_20261117_v1')
guard=install_worker_read_guard(r)
assert read(r/'scope.json')['total_cases']==40
for path in [REFERENCE/'results.json', *map(Path,guard['evaluation_label_paths_denied'])]:
    try:
        path.open('rb')
    except RuntimeError as error:
        assert 'old experiment or label' in str(error)
    else:
        raise AssertionError('Read guard allowed forbidden source')
print('guard passed; no model loaded')
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=dict(os.environ, CUDA_VISIBLE_DEVICES=""),
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "guard passed" in result.stdout
