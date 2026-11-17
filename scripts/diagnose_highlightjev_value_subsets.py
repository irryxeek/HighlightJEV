"""CPU-only removal ablations on frozen QV20/Mr.HiSum20 TG probabilities."""

import argparse
import csv
import itertools
import json
import os
import shutil
import time
import traceback
from collections import Counter
from pathlib import Path

import numpy as np

from highlightjev.campaign import read
from highlightjev.contracts import DIMENSIONS, file_digest, write_json
from highlightjev.full_eval import paired_cluster_interval
from highlightjev.query_transfer_analysis import checked_runtime, qv_truth
from highlightjev.tg_pilot import independent_probabilities, project_curve
from highlightjev.tg_svh_context import weighted_curve

SUBSETS = tuple(s for k in range(1, 6) for s in itertools.combinations(DIMENSIONS, k))
MODES = ("equal", "context")


def subset_curve(curves, keep, weights=None):
    """Remove dimensions before projection; retain frozen within-subset weight ratios."""
    if not keep or len(set(keep)) != len(keep) or any(d not in DIMENSIONS for d in keep):
        raise ValueError("Expected a nonempty unique subset of the five dimensions")
    keep = tuple(d for d in DIMENSIONS if d in keep)
    n = len(curves[DIMENSIONS[0]])
    checked = {d: independent_probabilities(curves[d], n) for d in DIMENSIONS}
    if weights is not None:
        if set(weights) != set(DIMENSIONS) or any(not np.isfinite(w) or w < 0 for w in weights.values()):
            raise ValueError("Invalid original weights")
        if not np.isclose(sum(weights.values()), 1, atol=1e-12, rtol=0):
            raise ValueError("Original weights must sum to one")
        if sum(weights[d] for d in keep) <= 0:
            raise ValueError("Retained dimensions have zero total weight")
    if len(keep) == 1:
        return checked[keep[0]]
    if weights is None or len({weights[d] for d in keep}) == 1:
        return [sum(x) / len(keep) for x in zip(*(checked[d] for d in keep), strict=True)]
    if keep == tuple(DIMENSIONS):
        return weighted_curve(checked, weights)
    total = sum(weights[d] for d in keep)
    normalized = {d: weights[d] / total for d in keep}
    return [sum(normalized[d] * checked[d][i] for d in keep) for i in range(n)]


def select_without_source(metrics, rows, metric, choices, held_source):
    """Select on other source videos only; never read held-source outcomes."""
    train = [r for r in rows if r["source_video"] != held_source]
    if not train or not choices:
        raise ValueError("No disjoint training sources or subset choices")
    scores = {a: float(np.mean([metrics[r["key"]][a][metric] for r in train])) for a in choices}
    # choices are sorted by subset size then immutable dimension order.
    winner = max(choices, key=scores.get)
    return winner, [r["key"] for r in train], scores[winner]


def main(source, out):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Explicit CPU-only execution required")
    start = time.monotonic()
    scope, context = read(source / "scope.json"), read(source / "results.json")
    if context["completed"] != 40 or context["missing"]:
        raise ValueError("Require all frozen QV20 and Mr.HiSum20 cases")
    assert Counter(r["dataset"] for r in scope["cases"]) == {"qv": 20, "mrhisum": 20}
    assert file_digest(source / "results.json") == read(source / "complete.json")["results_sha256"]
    reference = Path(scope["reference_root"])
    prior = read(reference / "results.json")
    old_mean = read(Path(scope["mean_reference_root"]) / "results.json")
    arms = {mode + ":" + "+".join(s): {"mode": mode, "keep": list(s)} for mode in MODES for s in SUBSETS}
    out.mkdir(parents=True, exist_ok=False)
    protected = dict(read(source / "prior_predictions.json")["files"])
    for p in source.rglob("*"):
        if p.is_file() and p.suffix in (".json", ".jsonl", ".csv", ".md", ".py", ".log"):
            protected[str(p)] = file_digest(p)
    assert all(file_digest(p) == sha for p, sha in protected.items())
    write_json(out / "protected_before.json", protected)
    write_json(
        out / "protocol.json",
        {
            "version": "VALUE_SUBSET_CPU_20261116_V1",
            "source": str(source),
            "source_results_sha256": file_digest(source / "results.json"),
            "cases": scope["cases"],
            "arms": arms,
            "intervention": "Only remove dimensions from original M2/M4 curves; native-cell mean or frozen weight renormalization, then unchanged projection",
            "context_fallback": "Keep the original video-level unknown-to-equal fallback; do not reinterpret unknowns after removal",
            "selection": "All 31 nonempty global subsets per mode, including all five; no per-sample GT oracle",
            "exploratory_best": "Dataset-global best subset on primary mAP is posthoc; no independent confirmation claim",
            "selection_check": "Leave one source video out; fit subset choice on remaining sources by mean primary AP, tie prefers smaller then fixed dimension order",
            "selection_check_limit": "Previously observed development set and shared prompts; exploratory, not independent validation; CI is descriptive",
            "metrics": {"qv": ["VeryGood_mAP", "VeryGood_Hit1"], "mrhisum": ["mAP50", "mAP15"]},
            "no_summary_F1_claim": True,
            "new_model_calls": 0,
            "new_tokens": 0,
            "gpu_allocations": 0,
            "gpu_seconds": 0,
            "model_worker_starts": 0,
        },
    )
    shutil.copy2(__file__, out / "analysis_source.py")
    binding, qv, helpers, h5py, _ = checked_runtime(source)
    labels = {str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())}
    per_case, check_count, all_weighted = {}, 0, "context:" + "+".join(DIMENSIONS)
    all_equal = "equal:" + "+".join(DIMENSIONS)
    with h5py.File(binding["mr_labels"], "r") as mr:
        for row in scope["cases"]:
            key = row["key"]
            pred = read(reference / "cases" / key / "prediction.json")
            if pred["bounds"] != read(source / "inputs" / key / "input.json")["score_bounds"]:
                raise ValueError("Frozen native time grid changed")
            w = context["weights"][key]["weights"]
            curves = {
                a: [
                    c["score"]
                    for c in project_curve(
                        subset_curve(
                            pred["dimension_probabilities"],
                            meta["keep"],
                            w if meta["mode"] == "context" else None,
                        ),
                        pred["bounds"],
                        row["annotation_duration"],
                        row["grid_seconds"],
                    )
                ]
                for a, meta in arms.items()
            }
            single = read(Path(row["single_tg_source"]) / "dense.json")
            curves["TG_single"] = [c["score"] for c in single]
            for v in curves.values():
                assert len(v) == len(curves["TG_single"]) and np.isfinite(v).all()
                assert min(v) >= 0 and max(v) <= 1
            saved = read(source / "cases" / key / "weighted_prediction.json")
            assert curves[all_weighted] == [c["score"] for c in saved["dense"]]
            if row["dataset"] == "qv":
                truth = qv_truth(row, labels, qv)
                measured = {
                    a: {
                        "VeryGood_mAP": 100
                        * float(
                            np.mean(
                                [
                                    qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(v)))[2]
                                    for j in range(3)
                                ]
                            )
                        ),
                        "VeryGood_Hit1": 100 * float(truth[int(np.argmax(v))].max()),
                    }
                    for a, v in curves.items()
                }
            else:
                gt = mr[row["vid"]]["gtscore"][:]
                if len(gt) != row["duration"]:
                    raise ValueError("Frozen annotation time grid changed")
                hd = {a: helpers["hd_metrics"](v, gt) for a, v in curves.items()}
                measured = {a: {"mAP50": float(v["AP50"]), "mAP15": float(v["AP15"])} for a, v in hd.items()}
            expected = {
                "TG_single": prior["per_case"][key]["TG_single"],
                all_equal: old_mean["per_case"][key]["TG5_mean"],
                all_weighted: context["per_case"][key]["TG5_context_weighted"],
            }
            expected.update({mode + ":" + d: prior["per_case"][key][d] for mode in MODES for d in DIMENSIONS})
            for arm, target in expected.items():
                for metric, value in measured[arm].items():
                    if abs(value - target[metric]) > 1e-8:
                        raise ValueError(f"Old metric mismatch: {key}/{arm}/{metric}")
                    check_count += 1
            per_case[key] = measured
            print(f"Evaluated {len(per_case)}/40: {key}", flush=True)
    summary, pairs, selected, selection_check = {}, {}, {}, {}
    for ds in ("qv", "mrhisum"):
        rows = [r for r in scope["cases"] if r["dataset"] == ds]
        metric = "VeryGood_mAP" if ds == "qv" else "mAP50"
        keys, groups = [r["key"] for r in rows], [r["source_video"] for r in rows]
        names = list(per_case[keys[0]])
        summary[ds] = {
            a: {m: float(np.mean([per_case[k][a][m] for k in keys])) for m in per_case[keys[0]][a]}
            for a in names
        }
        pairs[ds] = {
            a: {
                control: paired_cluster_interval(
                    [per_case[k][a][metric] - per_case[k][control][metric] for k in keys], groups
                )
                for control in ("TG_single", all_equal if arms[a]["mode"] == "equal" else all_weighted)
            }
            for a in arms
        }
        selected[ds], selection_check[ds] = {}, {}
        for mode in MODES:
            choices = [a for a in arms if arms[a]["mode"] == mode]
            selected[ds][mode] = {
                "all_subsets": max(choices, key=lambda a: summary[ds][a][metric]),
                "by_size": {
                    str(n): max(
                        [a for a in choices if len(arms[a]["keep"]) == n],
                        key=lambda a: summary[ds][a][metric],
                    )
                    for n in range(1, 6)
                },
            }
            folds, held_metrics = [], {}
            for group in sorted(set(groups)):
                chosen, train, train_ap = select_without_source(per_case, rows, metric, choices, group)
                held = [r["key"] for r in rows if r["source_video"] == group]
                assert not set(train).intersection(held)
                folds.append(
                    {
                        "held_source": group,
                        "train_cases": train,
                        "held_cases": held,
                        "selected_subset": chosen,
                        "training_mean_AP": train_ap,
                    }
                )
                held_metrics.update({k: per_case[k][chosen] for k in held})
            selection_check[ds][mode] = {
                "folds": folds,
                "selected_counts": dict(Counter(f["selected_subset"] for f in folds)),
                "summary": {
                    m: float(np.mean([held_metrics[k][m] for k in keys])) for m in held_metrics[keys[0]]
                },
                "paired_to_single_descriptive": paired_cluster_interval(
                    [held_metrics[k][metric] - per_case[k]["TG_single"][metric] for k in keys], groups
                ),
                "independent_validation": False,
            }
    assert not helpers["torch"].cuda.is_initialized()
    assert all(file_digest(p) == sha for p, sha in protected.items())
    result = {
        "status": "complete",
        "full_denominators": {"qv": 20, "mrhisum": 20},
        "source_video_counts": {"qv": 6, "mrhisum": 20},
        "summary": summary,
        "per_case": per_case,
        "paired_primary_mAP": pairs,
        "posthoc_best_subsets": selected,
        "leave_source_out": selection_check,
        "all_31_subsets_reported": True,
        "new_model_calls": 0,
        "new_tokens": 0,
        "gpu_seconds": 0,
        "gpu_allocations": 0,
        "model_worker_starts": 0,
        "old_files_unchanged": len(protected),
        "old_metric_values_reproduced": check_count,
        "CUDA_initialized": False,
        "cpu_wall_seconds": time.monotonic() - start,
        "not_independent_validation": True,
    }
    write_json(out / "results.json", result)
    with (out / "summary.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=["dataset", "arm", "metric", "value"])
        writer.writeheader()
        writer.writerows(
            {"dataset": ds, "arm": a, "metric": m, "value": v}
            for ds, aa in summary.items()
            for a, mm in aa.items()
            for m, v in mm.items()
        )
    write_json(
        out / "complete.json",
        {
            "status": "complete",
            "results_sha256": file_digest(out / "results.json"),
            "old_files_unchanged": len(protected),
            "new_model_calls": 0,
            "gpu_seconds": 0,
        },
    )
    print(
        json.dumps(
            {"posthoc_best": selected, "cpu_wall_seconds": result["cpu_wall_seconds"]}, ensure_ascii=False
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        main(args.source, args.out)
    except Exception:
        if args.out.exists() and not (args.out / "complete.json").exists():
            write_json(args.out / "failure.json", {"traceback": traceback.format_exc(), "new_model_calls": 0})
        raise
