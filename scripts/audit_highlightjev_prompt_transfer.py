"""CPU replay of the two-stage M2/M4 prompt run; never constructs a model."""

import argparse
import json
from collections import Counter
from pathlib import Path

from highlightjev.contracts import (
    DIMENSIONS,
    Interval,
    ScoredInterval,
    dense_export,
    file_digest,
    grade,
    write_json,
)
from highlightjev.package_value_prompts import apply_guidance
from highlightjev.prompt_resume import continuation_gate


def read(path):
    return json.loads(Path(path).read_text())


def audit(root):
    spec, reuse = read(root / "scope.json"), read(root / "reuse.json")
    previous, baseline = Path(spec["previous_run"]), Path(spec["baseline_run"])
    exits = read(root / "all_workers_exited.json")
    assert exits["status"] == "complete"
    assert all(not Path(f"/proc/{r['worker_pid']}").exists() for r in exits["exits"].values())
    source_checks, frozen_checks = 0, 0
    for run in (baseline, previous, root):
        frozen = read(run / "preparation.json")
        for name, sha in frozen["source_files"].items():
            assert file_digest(name) == sha, name
            source_checks += 1
        for name, sha in frozen["files"].items():
            assert file_digest(run / name) == sha, str(run / name)
            frozen_checks += 1
    for name, sha in reuse["prior_ledger_sha256"].items():
        assert file_digest(name) == sha, name
    for name, sha in read(root / "baseline_binding.json")["files_sha256"].items():
        assert file_digest(baseline / name) == sha, name

    answers, references, starts, successes, phase_counts, stages, ledgers = {}, {}, [], [], Counter(), {}, {}
    duplicate_completed = []
    for run in (previous, root):
        run_starts, run_done, interrupted = [], [], []
        for shard in range(4):
            path = run / f"shard_{shard}/requests.jsonl"
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            charged = {r["attempt"]: r for r in rows if r["status"] == "started"}
            done = {r["attempt"]: r for r in rows if r["status"] == "complete"}
            assert len(charged) == sum(r["status"] == "started" for r in rows)
            assert len(done) == sum(r["status"] == "complete" for r in rows)
            assert not any(r["status"] == "failed" for r in rows)
            assert done.keys() <= charged.keys()
            ledgers[str(path)] = file_digest(path)
            for attempt, r in done.items():
                assert all(charged[attempt][k] == r[k] for k in ("question", "phase", "input_tokens"))
                grade(r["probabilities"])
                phase_counts[r["phase"]] += 1
                qid, phase = r["question"]["id"], r["phase"]
                target, key = (answers, qid) if phase == "pipeline" else (references, (qid, phase))
                if key in target:
                    duplicate_completed.append(str(key))
                target[key] = r["probabilities"]
            for attempt, r in charged.items():
                if attempt not in done:
                    interrupted.append({"shard": shard, "attempt": attempt, "question_id": r["question"]["id"],
                                        "input_tokens": r["input_tokens"], "phase": r["phase"]})
            run_starts.extend(charged.values())
            run_done.extend(done.values())
        starts.extend(run_starts)
        successes.extend(run_done)
        stages[run.name] = {"attempts": len(run_starts), "successes": len(run_done),
            "interrupted": interrupted, "logical_input_tokens": sum(r["input_tokens"] for r in run_starts),
            "gpu_seconds": read(run / "all_workers_exited.json")["gpu_seconds"], "worker_starts": 4}
    assert not duplicate_completed and len(starts) == 8103 and len(successes) == 8100
    assert phase_counts == {"pipeline": 8040, "cache_reference_fresh": 30, "cache_repeat_after_other_questions": 30}
    assert not stages[root.name]["interrupted"]
    assert stages[previous.name]["interrupted"] == reuse["interrupted_requests_to_retry_once"]

    dimensions, cases, checks, reused, paired_inputs = {}, {}, {}, 0, 0
    for row in spec["cases"]:
        key, ds = row["key"], row["dataset"]
        folder = root / f"shard_{row['shard']}" / key
        old_folder = baseline / f"shard_{row['shard']}" / key
        items = read(root / "inputs" / key / "questions.json")
        old_items = read(baseline / "inputs" / key / "questions.json")
        assert file_digest(root / "inputs" / key / "input.json") == file_digest(baseline / "inputs" / key / "input.json")
        assert file_digest(root / "inputs" / key / "pixels.npy") == file_digest(baseline / "inputs" / key / "pixels.npy")
        for old, new in zip(old_items, items, strict=True):
            assert new == old | {"question": apply_guidance(old["question"], old["dimension"])}
            paired_inputs += 1
        exported = read(folder / "l1.json")
        rebuilt, dims = [], {}
        for item in items:
            qid = item["question"]["id"]
            dims[item["dimension"]] = grade(answers[qid])
            if qid in reuse["cases"][key]["formal"]:
                assert answers[qid] == reuse["cases"][key]["formal"][qid]
                reused += 1
            if len(dims) == 5:
                rebuilt.append(ScoredInterval(Interval(**item["interval"]), dims))
                dims = {}
        assert [x.as_dict() for x in rebuilt] == exported
        assert dense_export(rebuilt, row["duration"], row["grid_seconds"]) == read(folder / "dense.json")
        assert read(folder / "complete.json")["status"] == "complete"
        check = read(folder / "cache_validation.json")
        original = read(old_folder / "cache_validation.json")
        first = items[0]["question"]["id"]
        recalculated = continuation_gate(answers[first], references[(first, "cache_repeat_after_other_questions")],
                                        references[(first, "cache_reference_fresh")], check["cache"])
        assert all(check[k] == v for k, v in recalculated.items())
        assert recalculated["cached_gate_passed"]
        assert all(check[k] == original[k] for k in ("prefix_sha256", "feature_id"))
        checks[key] = recalculated | {"same_original_visual_feature_and_prefix": True}
        old_l1 = read(old_folder / "l1.json")
        per_case = {}
        for arm, windows in (("original_L1", old_l1), ("M2_M4_L1", exported)):
            summary = {"windows": len(windows), "all_unknown": sum(w["score"] is None for w in windows),
                "unknown_by_dimension": {d: sum(w["dimensions"][d]["unknown"] for w in windows) for d in DIMENSIONS},
                "dominant_counts": dict(Counter(w["dominant"] or "unknown" for w in windows))}
            per_case[arm] = summary
            total = dimensions.setdefault(ds, {}).setdefault(arm, {"windows": 0, "all_unknown": 0,
                "unknown_by_dimension": Counter(), "dominant_counts": Counter()})
            total["windows"] += summary["windows"]
            total["all_unknown"] += summary["all_unknown"]
            total["unknown_by_dimension"].update(summary["unknown_by_dimension"])
            total["dominant_counts"].update(summary["dominant_counts"])
        cases[key] = per_case
    assert paired_inputs == 8040 and reused == 999
    cumulative = {"attempts": len(starts), "successes": len(successes), "old_interrupted": 3,
        "explicit_interrupted_recoveries": 3, "automatic_retries": 0, "success_phase_counts": dict(phase_counts),
        "logical_input_tokens": sum(r["input_tokens"] for r in starts), "generated_tokens": 0,
        "gpu_seconds": sum(s["gpu_seconds"] for s in stages.values()), "worker_starts": 8,
        "reused_successes": 1006, "new_successes_on_continuation": stages[root.name]["successes"]}
    assert cumulative["logical_input_tokens"] <= spec["max_cumulative_logical_input_tokens"]
    assert cumulative["gpu_seconds"] <= spec["max_cumulative_gpu_seconds"]
    result = {"status": "passed", "source_hashes_checked": source_checks, "frozen_files_checked": frozen_checks,
        "paired_questions_only_guidance_suffix_changed": paired_inputs, "reused_formal_probabilities_verified": reused,
        "all_predictions_replayed_exactly": 30, "all_workers_exited": True,
        "ledger_sha256": ledgers, "stages": stages, "cumulative_cost": cumulative,
        "cache_checks": checks, "max_repeat_abs_error": max(x["repeat_max_abs_error"] for x in checks.values()),
        "max_fresh_abs_error": max(x["fresh_max_abs_error"] for x in checks.values()),
        "original_gate_failure_cases": [k for k, v in checks.items() if not v["original_0_01_gate_passed"]],
        "fresh_unknown_flip_cases": [k for k, v in checks.items() if v["fresh_unknown_flip"]],
        "dimensions": dimensions, "per_case": cases, "new_model_calls_during_audit": 0,
        "audit_script_sha256": file_digest(__file__)}
    write_json(root / "continuation_audit.json", result)
    print(json.dumps({k: result[k] for k in ("status", "cumulative_cost", "max_repeat_abs_error", "max_fresh_abs_error",
                                           "original_gate_failure_cases", "fresh_unknown_flip_cases", "dimensions")}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    audit(parser.parse_args().root)
