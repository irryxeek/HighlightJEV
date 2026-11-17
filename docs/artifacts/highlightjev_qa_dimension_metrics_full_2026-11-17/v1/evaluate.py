"""CPU-only full-scope evaluation of saved original five-dimensional QA scores."""

import csv
import json
import math
import os
import time
from pathlib import Path

import numpy as np

from highlightjev.contracts import (
    DIMENSIONS, Interval, ScoredInterval, dense_export, file_digest, grade, write_json,
)
from highlightjev.evaluate_l1 import validate_dense
from highlightjev.query_transfer_analysis import checked_runtime, official_case_metrics
from highlightjev.qv_tail_repair import annotation_grid


assert os.environ.get("CUDA_VISIBLE_DEVICES") == ""
START = time.monotonic()
RUNS = Path("/ssd/linyifei/highlightjev/runs")
SOURCES = {
    "qv": RUNS / "tg_full_qv1550_20261113_v1",
    "mrhisum": RUNS / "tg_full_mr1888_20261113_v1",
}
RUNTIME = RUNS / "l1_decision_qv20_mr20_20261116_v1"
OUT = Path(__file__).resolve().parent
assert not (OUT / "results.json").exists(), "Preserve completed evaluation"
ARMS = list(DIMENSIONS) + ["QA5_max", "TG_single"]
protected = {str(Path(__file__).resolve()): file_digest(__file__)}


def read(path):
    return json.loads(Path(path).read_text())


def protect(path):
    path = Path(path)
    digest = file_digest(path)
    if str(path) in protected:
        assert protected[str(path)] == digest, str(path)
    protected[str(path)] = digest
    return digest


for name in ("scope.json", "complete.json", "evaluation_binding.json", "metric_sources.json"):
    protect(RUNTIME / name)
for path in read(RUNTIME / "metric_sources.json"):
    protect(path)
for path in (
    "src/highlightjev/contracts.py", "src/highlightjev/evaluate_l1.py",
    "src/highlightjev/query_transfer_analysis.py", "src/highlightjev/qv_tail_repair.py",
    "src/highlightjev/tg_value_pilot.py", "src/highlightjev/tg_mr_full.py",
):
    protect(Path(path).resolve())

rows, references = [], {}
for dataset, root in SOURCES.items():
    spec, done, old = (read(root / name) for name in ("scope.json", "complete.json", "results.json"))
    assert done["status"] == "complete"
    for name in ("scope.json", "complete.json", "results.json"):
        protect(root / name)
    assert protected[str(root / "results.json")] == done["results_sha256"]
    references[dataset] = old
    rows.extend(dict(row, single_tg_source=str(root / "cases" / row["key"])) for row in spec["cases"])
assert len(rows) == len({row["key"] for row in rows}) == 3438
assert sum(row["dataset"] == "qv" for row in rows) == 1550
assert sum(row["dataset"] == "mrhisum" for row in rows) == 1888
repaired = [r["key"] for r in rows if r["duration"] != r["annotation_duration"]]
assert len(repaired) == 26 and all(k.startswith("qv_") for k in repaired)
protocol = {
    "scope": {"qv": {"split": "validation", "queries": 1550},
              "mrhisum": {"split": "test_available", "videos": 1888, "official_test": 2000, "unavailable": 112}},
    "model": "VideoJev-4B official Cached, original L1 QA",
    "grade": "0..5 plus U; original seven-option conditional expectation, U wins ties",
    "source_windows_seconds": 3, "arms": ARMS,
    "projection": "Original dense_export, overlap weighted; QV2s / Mr1s, unknown sentinel -1 retained",
    "qv_repaired_tails": repaired,
    "tail_policy": "Use real temporal support; existing annotation_grid export only, no invented prediction",
    "metrics": "QV VeryGood mAP/Hit1; Mr official 5s AP50/AP15, original KTS15% summary F1",
    "subset_policy": "Every row in both frozen full scopes; no selection by labels or predictions",
    "new_model_calls": 0, "new_tokens": 0, "new_GPU_seconds": 0,
    "CUDA_VISIBLE_DEVICES": "", "GPU_allocations": 0,
}
write_json(OUT / "protocol.json", protocol)
write_json(OUT / "scope.json", {"source_runs": {k: str(v) for k, v in SOURCES.items()}, "cases": rows})

curves, details = {}, {}
for index, row in enumerate(rows, 1):
    key, qa, tg = row["key"], Path(row["qa_source"]), Path(row["single_tg_source"])
    qa_done, tg_done = read(qa / "complete.json"), read(tg / "complete.json")
    assert qa_done["status"] == tg_done["status"] == "complete", key
    protect(qa / "complete.json")
    protect(tg / "complete.json")
    for folder, names, done in ((qa, ("l1.json", "dense.json"), qa_done), (tg, ("dense.json",), tg_done)):
        for name in names:
            assert protect(folder / name) == done["files"][name], (key, name)
    l1 = read(qa / "l1.json")
    assert len(l1) == math.ceil(row["duration"] / 3), key
    full = []
    for i, window in enumerate(l1):
        assert window["status"] == "complete" and set(window["dimensions"]) == set(DIMENSIONS), key
        assert window["interval"]["start"] == 3 * i, key
        assert window["interval"]["end"] == min(3 * i + 3, row["duration"]), key
        assert all(grade(window["dimensions"][d]["probabilities"]) == window["dimensions"][d] for d in DIMENSIONS), key
        item = ScoredInterval(Interval(**window["interval"]), window["dimensions"], window["status"])
        assert item.score == window["score"], key
        full.append(item)
    aggregate = dense_export(full, row["duration"], row["grid_seconds"])
    assert aggregate == read(qa / "dense.json"), (key, "Original max curve differs")
    if key in repaired:
        assert protect(qa / "dense_annotation.json") == qa_done["files"]["dense_annotation.json"], key
        aggregate = annotation_grid(aggregate, row["annotation_duration"], row["duration"])
        assert aggregate == read(qa / "dense_annotation.json"), key
    curves[key] = {
        "QA5_max": validate_dense(aggregate, row["annotation_duration"], row["grid_seconds"]),
        "TG_single": validate_dense(read(tg / "dense.json"), row["annotation_duration"], row["grid_seconds"]),
    }
    details[key] = {}
    for dimension in DIMENSIONS:
        items = [ScoredInterval(Interval(**w["interval"]), {dimension: w["dimensions"][dimension]}, w["status"]) for w in l1]
        cells = dense_export(items, row["duration"], row["grid_seconds"])
        if key in repaired:
            cells = annotation_grid(cells, row["annotation_duration"], row["duration"])
        curves[key][dimension] = validate_dense(cells, row["annotation_duration"], row["grid_seconds"])
        unknown = [w for w in l1 if w["dimensions"][dimension]["score"] is None]
        details[key][dimension] = {
            "source_windows": len(l1), "unknown_source_windows": len(unknown),
            "unknown_seconds": sum(w["interval"]["end"] - w["interval"]["start"] for w in unknown),
            "duration": row["duration"], "all_unknown": len(unknown) == len(l1),
        }
    if index % 200 == 0 or index == len(rows):
        print(f"curves frozen in memory: {index}/{len(rows)}, elapsed {time.monotonic() - START:.1f}s", flush=True)

write_json(OUT / "frozen_curves.json", curves)
write_json(OUT / "source_hashes_before.json", protected)
# Open label values only after freezing all curves and the complete case list.
binding, qv, helpers, h5py, _ = checked_runtime(RUNTIME)
labels = {str(x["qid"]): x for x in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())}
per_case = {}
with h5py.File(binding["mr_labels"], "r") as mr:
    for index, row in enumerate(rows, 1):
        key, dataset = row["key"], row["dataset"]
        per_case[key] = official_case_metrics(row, curves[key], labels, mr, qv, helpers)
        prior = references[dataset]["per_case"][key]
        if dataset == "qv":
            prior = prior["hd"]
        for arm, prior_name in (("QA5_max", "L1_QA_4B"), ("TG_single", "TG_4B")):
            for metric, value in per_case[key][arm].items():
                assert abs(value - prior[prior_name][metric]) < 1e-8, (key, arm, metric, value, prior[prior_name][metric])
        if index % 200 == 0 or index == len(rows):
            print(f"evaluated: {index}/{len(rows)}, elapsed {time.monotonic() - START:.1f}s", flush=True)

summary, unknown = {}, {}
for dataset in SOURCES:
    own = [r for r in rows if r["dataset"] == dataset]
    metrics = list(per_case[own[0]["key"]]["QA5_max"])
    summary[dataset] = {arm: {m: float(np.mean([per_case[r["key"]][arm][m] for r in own])) for m in metrics} for arm in ARMS}
    unknown[dataset] = {d: {
        "unknown_source_windows": sum(details[r["key"]][d]["unknown_source_windows"] for r in own),
        "source_windows": sum(details[r["key"]][d]["source_windows"] for r in own),
        "unknown_seconds_pct": 100 * sum(details[r["key"]][d]["unknown_seconds"] for r in own) / sum(r["duration"] for r in own),
        "all_unknown_cases": sum(details[r["key"]][d]["all_unknown"] for r in own),
    } for d in DIMENSIONS}
    for arm, prior_name in (("QA5_max", "L1_QA_4B"), ("TG_single", "TG_4B")):
        assert all(abs(v - references[dataset]["hd"][prior_name][m]) < 1e-8 for m, v in summary[dataset][arm].items())

# Check exact agreement with the already completed 20+20 dimension analysis.
small_path = OUT.parents[1] / "highlightjev_qa_dimension_metrics_qv20_mr20_2026-11-17" / "v1" / "results.json"
small = read(small_path)
for key, arms in small["per_case"].items():
    for arm, metrics in arms.items():
        assert all(abs(value - per_case[key][arm][m]) < 1e-8 for m, value in metrics.items()), (key, arm, "small reference mismatch")
assert all(file_digest(path) == sha for path, sha in protected.items()), "Historical source changed"
assert not helpers["torch"].cuda.is_initialized()
result = {
    "scope": protocol["scope"], "units": "percent", "summary": summary, "per_case": per_case,
    "unknown": unknown, "details": details, "repaired_qv_cases_included": repaired,
    "baseline_per_case_metrics_exactly_reproduced": True, "small40_dimension_metrics_exactly_reproduced": True,
    "new_model_calls": 0, "new_GPU_seconds": 0,
    "interpretation": "Standalone dimension scores evaluated for highlight detection, not dimension classification accuracy; same exporter and summary selector; descriptive post-hoc comparisons, not tuning on test labels.",
}
write_json(OUT / "results.json", result)
with (OUT / "per_case_metrics.csv").open("w") as stream:
    writer = csv.writer(stream)
    writer.writerow(["dataset", "key", "arm", "metric", "value"])
    for row in rows:
        for arm, metrics in per_case[row["key"]].items():
            for metric, value in metrics.items():
                writer.writerow([row["dataset"], row["key"], arm, metric, value])
write_json(OUT / "verification_receipt.json", {
    "status": "complete", "cases": len(rows), "protected_source_files": len(protected),
    "source_hashes_unchanged": True, "all_original_grade_probabilities_verified": True,
    "all_original_max_curves_equal": True, "repaired_qv_tail_exports_equal": True,
    "original_QA_TG_per_case_metrics_equal": True, "small40_dimension_metrics_equal": True,
    "new_model_calls": 0, "new_experiment_tokens": 0, "GPU_allocations": 0, "new_GPU_seconds": 0,
    "CUDA_initialized": False, "CPU_wall_seconds": time.monotonic() - START,
    "script_sha256": file_digest(__file__), "result_sha256": file_digest(OUT / "results.json"),
    "frozen_curves_sha256": file_digest(OUT / "frozen_curves.json"),
})
write_json(OUT / "manifest.json", {p.name: file_digest(p) for p in sorted(OUT.iterdir()) if p.is_file() and p.name != "manifest.json"})
print(json.dumps({"summary": summary, "unknown": unknown}, indent=2), flush=True)
