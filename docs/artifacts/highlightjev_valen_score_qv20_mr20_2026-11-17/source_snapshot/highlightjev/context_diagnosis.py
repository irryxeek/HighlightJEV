"""CPU diagnostics separating weighting effects from shared TG ranking errors."""

import argparse
import csv
import json
import os
import shutil
import time
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import DIMENSIONS, file_digest, write_json
from .query_transfer_analysis import checked_runtime, old_curves, qv_truth
from .tg_fusion_analysis import rank_ranges

EPS = 1e-8
PRIMARY = "TG5_context_weighted"
MEAN = "TG5_M2M4_mean"
SINGLE = "TG_single"


def pair_partition(matrix, single, mean, weighted, truth, weights, eval_scores=None):
    """Separate strict ranking regressions, ties and nonnegative-fusion limits.

    Rows of matrix are dimensions; columns are evaluation cells. Ground truth
    is used only for retrospective diagnosis. No weights are fitted. Official
    evaluation scores identify regressions; raw probabilities explain margins.
    """
    x, b, m, s, y, w = map(np.asarray, (matrix, single, mean, weighted, truth, weights))
    if x.shape != (5, len(b)) or any(a.shape != b.shape for a in (m, s, y)):
        raise ValueError("Inconsistent diagnostic grid")
    if not np.isin(y, [0, 1]).all() or w.shape != (5,) or np.any(w < 0):
        raise ValueError("Require binary labels and five nonnegative weights")
    if not all(np.isfinite(a).all() for a in (x, b, m, s, w)) or abs(w.sum() - 1) > 1e-10:
        raise ValueError("Invalid diagnostic scores or weights")
    if not np.allclose(w @ x, s, atol=1e-10, rtol=1e-10):
        raise ValueError("Weighting does not reconstruct the raw evaluation grid")
    official = eval_scores or {SINGLE: b, MEAN: m, PRIMARY: s}
    eb, em, es = (np.asarray(official[a]) for a in (SINGLE, MEAN, PRIMARY))
    if any(a.shape != b.shape or not np.isfinite(a).all() for a in (eb, em, es)):
        raise ValueError("Invalid official comparison scores")
    pos, neg = np.flatnonzero(y), np.flatnonzero(1 - y)
    counts = dict.fromkeys(
        (
            "positive_negative_pairs",
            "single_correct",
            "single_correct_weighted_reversed",
            "single_correct_weighted_tied",
            "single_reversed_weighted_correct",
            "strict_regression_all_five_reverse",
            "strict_regression_any_dimension_can_fix_pair",
            "strict_regression_near_zero",
            "mean_correct_weighted_reversed",
            "mean_reversed_weighted_correct",
        ),
        0,
    )
    counts["positive_negative_pairs"] = int(len(pos) * len(neg))
    errors = []
    for p in pos:
        for n in neg:
            db, dm, ds = eb[p] - eb[n], em[p] - em[n], es[p] - es[n]
            counts["single_correct"] += int(db > 0)
            counts["single_correct_weighted_tied"] += int(db > 0 and ds == 0)
            counts["single_reversed_weighted_correct"] += int(db < 0 and ds > 0)
            counts["mean_correct_weighted_reversed"] += int(dm > 0 and ds < 0)
            counts["mean_reversed_weighted_correct"] += int(dm < 0 and ds > 0)
            if not (db > 0 and ds < 0):
                continue
            counts["single_correct_weighted_reversed"] += 1
            margins = x[:, p] - x[:, n]
            if margins.max() < -EPS:
                kind = "all_five_reverse"
            elif margins.max() > EPS:
                kind = "any_dimension_can_fix_pair"
            else:
                kind = "near_zero"
            counts["strict_regression_" + kind] += 1
            contributions = w * margins
            changes = (w - 0.2) * margins
            assert abs(contributions.sum() - (s[p] - s[n])) < 1e-10
            assert abs(changes.sum() - ((s[p] - s[n]) - (m[p] - m[n]))) < 1e-10
            errors.append(
                {
                    "positive_cell": int(p),
                    "negative_cell": int(n),
                    "kind": kind,
                    "single_raw_margin": float(b[p] - b[n]),
                    "mean_raw_margin": float(m[p] - m[n]),
                    "weighted_raw_margin": float(s[p] - s[n]),
                    "mean_official_correct": bool(dm > 0),
                    "dimension_margins": dict(zip(DIMENSIONS, margins.tolist(), strict=True)),
                    "weighted_margin_contributions": dict(
                        zip(DIMENSIONS, contributions.tolist(), strict=True)
                    ),
                    "weight_change_margin_contributions": dict(
                        zip(DIMENSIONS, changes.tolist(), strict=True)
                    ),
                }
            )
    n = counts["single_correct_weighted_reversed"]
    counts["all_five_reverse_share_of_strict_regressions_pct"] = (
        100 * counts["strict_regression_all_five_reverse"] / n if n else None
    )
    return {
        "counts": counts,
        "strict_regressions": errors,
        "positive_cells": len(pos),
        "negative_cells": len(neg),
    }


def five_second_mean(values):
    a = np.asarray(values, dtype=float)
    return np.asarray([a[i : i + 5].mean() for i in range(0, len(a), 5)])


def primary_metric(row):
    return "VeryGood_mAP" if row["dataset"] == "qv" else "mAP50"


def choose_cases(scope, metrics):
    """Posthoc extremes for illustration, never a performance subset."""
    selected = {}
    for ds in ("qv", "mrhisum"):
        rows = [r for r in scope if r["dataset"] == ds]
        metric = primary_metric(rows[0])

        def delta(row, control, metric=metric):
            m = metrics[row["key"]]
            return m[PRIMARY][metric] - m[control][metric]

        for name, target in (
            ("largest_loss_to_single", min(rows, key=lambda r: (delta(r, SINGLE), r["key"]))),
            ("largest_harm_from_weighting", min(rows, key=lambda r: (delta(r, MEAN), r["key"]))),
            ("largest_help_from_weighting", max(rows, key=lambda r: (delta(r, MEAN), r["key"]))),
        ):
            selected.setdefault(target["key"], []).append(name)
    return selected


def run(root, out):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Explicit CPU-only diagnostics required")
    start = time.monotonic()
    source, scope = read(root / "results.json"), read(root / "scope.json")
    reference = Path(scope["reference_root"])
    old = read(reference / "results.json")
    assert source["completed"] == 40 and source["missing"] == []
    assert file_digest(root / "results.json") == read(root / "complete.json")["results_sha256"]
    selected = choose_cases(scope["cases"], source["per_case"])
    out.mkdir(parents=True, exist_ok=False)
    protected = dict(read(root / "prior_predictions.json")["files"])
    for path in root.rglob("*"):
        if path.is_file() and path.suffix in (".json", ".jsonl", ".py", ".csv", ".md", ".log"):
            protected[str(path)] = file_digest(path)
    write_json(
        out / "protocol.json",
        {
            "source": str(root),
            "source_results_sha256": file_digest(root / "results.json"),
            "cases": [r["key"] for r in scope["cases"]],
            "selected_illustrations": selected,
            "selection": "Per dataset: greatest AP loss to single, greatest weighting harm/help versus mean; deduplicate",
            "scope": "All fixed 20+20; illustrative selection does not change full-denominator statistics",
            "new_model_calls": 0,
            "new_tokens": 0,
            "gpu_seconds": 0,
            "worker_starts": 0,
            "pairs": "Each QV annotator separately >=4; Mr.HiSum official top50 and top15 on 5s grid",
            "regression": "Official single ranks positive strictly above negative, official weighted ranks strictly below",
            "unfixable_pair": "All five raw dimension margins < -1e-8: no nonnegative convex weighting can reverse this pair",
            "limitations": [
                "Pairwise repairable does not imply one global vector repairs all pairs",
                "Oracle best dimension uses GT and is not a deployable method or convex-fusion upper bound",
                "No dimension labels: score-scale statistics do not establish probability calibration",
                "No new independent test; full-dataset primary metrics retain their original semantics",
            ],
        },
    )
    write_json(out / "protected_before.json", protected)
    shutil.copy2(__file__, out / "analysis_source.py")
    binding, qv, helpers, h5py, _ = checked_runtime(root)
    labels_qv = {
        str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())
    }
    per_case, all_pairs, scales, metrics, artifacts = {}, [], [], {}, {}
    with h5py.File(binding["mr_labels"], "r") as mr:
        for row in scope["cases"]:
            key = row["key"]
            curves = old_curves(root, row)
            curves[PRIMARY] = read(root / "cases" / key / "weighted_prediction.json")["dense"]
            # Saved dense predictions are cell records; controls are score lists.
            curves[PRIMARY] = [c["score"] for c in curves[PRIMARY]]
            # Only the probability curves under diagnosis share a [0, 1] scale.
            # QA5 is an ordinal 0-5 reference and has no role in this decomposition.
            curves = {a: curves[a] for a in (SINGLE, MEAN, PRIMARY, *DIMENSIONS)}
            assert all(0 <= min(v) <= max(v) <= 1 for v in curves.values())
            w = np.asarray([source["weights"][key]["weights"][d] for d in DIMENSIONS])
            dim = np.asarray([curves[d] for d in DIMENSIONS])
            assert np.allclose(w @ dim, curves[PRIMARY], atol=1e-12, rtol=1e-12)
            all_metrics = {**old["per_case"][key], **source["per_case"][key]}
            metrics[key] = all_metrics
            if row["dataset"] == "qv":
                scores = {a: np.asarray(v, dtype=float) for a, v in curves.items()}
                official = scores
                raw_labels = qv.mk_gt_scores(labels_qv[str(row["qid"])])
                y = qv_truth(row, labels_qv, qv)
                targets = {f"VeryGood_annotator_{j}": y[:, j] for j in range(3)}
                times = [[i * 2, min(i * 2 + 2, row["annotation_duration"])] for i in range(len(y))]
            else:
                gt = np.asarray(mr[row["vid"]]["gtscore"][:])
                hd = {a: helpers["hd_metrics"](v, gt) for a, v in curves.items()}
                scores = {a: five_second_mean(v) for a, v in curves.items()}
                official = {a: np.asarray(v["official_normalized_scores"]) for a, v in hd.items()}
                for a in scores:
                    assert np.max(np.abs(scores[a] - hd[a]["pred_5s_scores"])) < 2e-7
                targets = {f"top{k}": np.asarray(v) for k, v in hd[SINGLE]["gt_binary"].items()}
                raw_labels = np.asarray(hd[SINGLE]["gt_5s_scores"])
                times = [[i * 5, min(i * 5 + 5, row["duration"])] for i in range(len(scores[SINGLE]))]
            matrix = np.asarray([scores[d] for d in DIMENSIONS])
            parts = {}
            for criterion, y in targets.items():
                part = pair_partition(matrix, scores[SINGLE], scores[MEAN], scores[PRIMARY], y, w, official)
                for error in part["strict_regressions"]:
                    all_pairs.append({"key": key, "dataset": row["dataset"], "criterion": criterion, **error})
                parts[criterion] = {k: v for k, v in part.items() if k != "strict_regressions"}
            metric = primary_metric(row)
            dimension_metrics = {d: all_metrics[d][metric] for d in DIMENSIONS}
            best = max(dimension_metrics.values())
            top_w = [d for i, d in enumerate(DIMENSIONS) if w[i] == w.max()]
            ranks = {a: rank_ranges(official[a]) for a in (SINGLE, MEAN, PRIMARY, *DIMENSIONS)}
            per_case[key] = {
                "dataset": row["dataset"],
                "query": row["query"],
                "primary_metric": metric,
                "single": all_metrics[SINGLE][metric],
                "mean": all_metrics[MEAN][metric],
                "weighted": all_metrics[PRIMARY][metric],
                "dimensions": dimension_metrics,
                "weights": dict(zip(DIMENSIONS, w.tolist(), strict=True)),
                "fallback": source["weights"][key]["fallback"],
                "best_dimension_oracle": best,
                "best_dimensions": [d for d, v in dimension_metrics.items() if abs(v - best) < 1e-8],
                "highest_weight_dimensions": top_w,
                "highest_weight_dimension_mean_metric": float(np.mean([dimension_metrics[d] for d in top_w])),
                "partitions": parts,
            }
            score_s = scores[PRIMARY]
            variance = float(np.var(score_s))
            for i, d in enumerate(DIMENSIONS):
                x = scores[d]
                cov = float(np.mean((x - x.mean()) * (score_s - score_s.mean())))
                scales.append(
                    {
                        "key": key,
                        "dataset": row["dataset"],
                        "dimension": d,
                        "weight": float(w[i]),
                        "mean_probability": float(x.mean()),
                        "std_probability": float(x.std()),
                        "p95_probability": float(np.quantile(x, 0.95)),
                        "weighted_std": float(w[i] * x.std()),
                        "covariance_variance_share": float(w[i] * cov / variance) if variance > 0 else None,
                        "dimension_metric": dimension_metrics[d],
                    }
                )
            if key in selected:
                relevant = [
                    v
                    for v in all_pairs
                    if v["key"] == key
                    and (
                        v["criterion"].startswith("VeryGood")
                        if row["dataset"] == "qv"
                        else v["criterion"] == "top50"
                    )
                ]
                examples = {}
                for kind in ("all_five_reverse", "any_dimension_can_fix_pair"):
                    pool = [v for v in relevant if v["kind"] == kind]
                    if pool:
                        examples[kind] = min(
                            pool,
                            key=lambda v: (
                                v["weighted_raw_margin"],
                                v["positive_cell"],
                                v["negative_cell"],
                                v["criterion"],
                            ),
                        )
                harmful = [v for v in relevant if v["mean_official_correct"]]
                if harmful:
                    examples["mean_correct_weighting_reverses"] = min(
                        harmful,
                        key=lambda v: (v["weighted_raw_margin"], v["positive_cell"], v["negative_cell"]),
                    )
                artifacts[key] = {
                    "selection_reasons": selected[key],
                    "query": row["query"],
                    "times": times,
                    "scores": {
                        a: v.tolist() for a, v in scores.items() if a in (SINGLE, MEAN, PRIMARY, *DIMENSIONS)
                    },
                    "official_scores": {
                        a: official[a].tolist() for a in (SINGLE, MEAN, PRIMARY, *DIMENSIONS)
                    },
                    "ranks": ranks,
                    "raw_labels": raw_labels.tolist(),
                    "targets": {a: v.tolist() for a, v in targets.items()},
                    "examples": examples,
                    "weights": per_case[key]["weights"],
                    "top_cells": {a: int(np.argmax(official[a])) for a in (SINGLE, MEAN, PRIMARY)},
                }
    totals = {}
    for ds, criterion in (("qv", "VeryGood"), ("mrhisum", "top50"), ("mrhisum", "top15")):
        cases = [v for v in per_case.values() if v["dataset"] == ds]
        counts = [
            p["counts"] for c in cases for name, p in c["partitions"].items() if name.startswith(criterion)
        ]
        keys = [k for k in counts[0] if not k.endswith("_pct")]
        pooled = {k: sum(c[k] for c in counts) for k in keys}
        n = pooled["single_correct_weighted_reversed"]
        pooled["all_five_reverse_share_of_strict_regressions_pct"] = (
            100 * pooled["strict_regression_all_five_reverse"] / n if n else None
        )
        per_video_ratios = []
        for c in cases:
            ps = [p["counts"] for name, p in c["partitions"].items() if name.startswith(criterion)]
            denom = sum(p["single_correct_weighted_reversed"] for p in ps)
            if denom:
                per_video_ratios.append(
                    100 * sum(p["strict_regression_all_five_reverse"] for p in ps) / denom
                )
        totals[ds + "/" + criterion] = {
            "pooled": pooled,
            "macro_case_common_reverse_pct": float(np.mean(per_video_ratios)) if per_video_ratios else None,
            "macro_defined_cases": len(per_video_ratios),
            "full_cases": 20,
        }
    summary = {}
    for ds in ("qv", "mrhisum"):
        rows = [v for v in per_case.values() if v["dataset"] == ds]
        summary[ds] = {
            "mean_minus_single_pp": float(np.mean([v["mean"] - v["single"] for v in rows])),
            "weighted_minus_mean_pp": float(np.mean([v["weighted"] - v["mean"] for v in rows])),
            "weighted_minus_single_pp": float(np.mean([v["weighted"] - v["single"] for v in rows])),
            "best_dimension_oracle_mean": float(np.mean([v["best_dimension_oracle"] for v in rows])),
            "cases_best_dimension_above_single": sum(
                v["best_dimension_oracle"] > v["single"] + 1e-8 for v in rows
            ),
            "cases_weighted_below_single": sum(v["weighted"] < v["single"] - 1e-8 for v in rows),
            "highest_weight_hits_best_dimension_nonfallback": sum(
                bool(set(v["highest_weight_dimensions"]) & set(v["best_dimensions"]))
                for v in rows
                if not v["fallback"]
            ),
            "nonfallback_cases": sum(not v["fallback"] for v in rows),
        }
    changed = [p for p, h in protected.items() if file_digest(p) != h]
    assert not changed, changed
    assert not helpers["torch"].cuda.is_initialized()
    result = {
        "summary": summary,
        "pair_totals": totals,
        "per_case": per_case,
        "illustrations": artifacts,
        "new_model_calls": 0,
        "gpu_seconds": 0,
        "cuda_initialized": False,
        "old_files_unchanged": len(protected),
        "note": "Oracle and pair partitions use GT for diagnosis, not new predictions; pairs are dependent and not AP contributions",
    }
    write_json(out / "results.json", result)
    for name, rows in (("pair_regressions", all_pairs), ("dimension_scales", scales)):
        with (out / (name + ".csv")).open("w") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(
                {k: json.dumps(v) if isinstance(v, dict) else v for k, v in row.items()} for row in rows
            )
    write_json(
        out / "complete.json",
        {
            "status": "complete",
            "cpu_elapsed_seconds": time.monotonic() - start,
            "new_model_calls": 0,
            "new_tokens": 0,
            "gpu_seconds": 0,
            "worker_starts": 0,
            "source_results_sha256": file_digest(root / "results.json"),
            "results_sha256": file_digest(out / "results.json"),
            "old_files_unchanged": len(protected),
        },
    )
    print(
        json.dumps(
            {"summary": summary, "pair_totals": totals, "selected_cases": selected}, ensure_ascii=False
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    run(args.source, args.output)
