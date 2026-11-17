"""CPU diagnosis of residual errors after explicit sport conditioning; no new inference."""

import argparse
import csv
import importlib.util
import os
import shutil
from pathlib import Path

import numpy as np
from diagnose_highlightjev_svh_tg import export, projection, rank_fusions, rank_range
from scipy.stats import spearmanr

from highlightjev.campaign import read
from highlightjev.contracts import DIMENSIONS, file_digest, write_json
from highlightjev.full_eval import paired_cluster_interval
from highlightjev.tg_fusion_analysis import mean_fusion, native_shares
from highlightjev.tg_value_pilot import fuse_max

PRIMARY = ("TG_single", "TG5_M2M4_max", "TG5_M2M4_mean", "TG5_sport_max", "TG5_sport_mean")
PRIOR = Path("/home/linyifei/MERIT/docs/artifacts/highlightjev_svh_tg_diagnosis_2026-11-15")


def diagnostic_curves(single, dims):
    """Fixed exploratory transformations, specified without looking at their AP."""
    arr = np.asarray([dims[d] for d in DIMENSIONS])
    result = {d: dims[d] for d in DIMENSIONS}
    result.update(rank_fusions(dims))
    for d in DIMENSIONS:
        others = np.asarray([dims[k] for k in DIMENSIONS if k != d])
        result["mean_without_" + d] = others.mean(axis=0).tolist()
        result["max_without_" + d] = others.max(axis=0).tolist()
    # Outcome/action were the strongest two single dimensions in the PRIOR diagnosis.
    action_result = np.asarray([dims["outcome"], dims["kinetic"]])
    result["outcome_kinetic_mean"] = action_result.mean(axis=0).tolist()
    result["outcome_kinetic_max"] = action_result.max(axis=0).tolist()
    result["single_times_mean"] = (np.asarray(single) * arr.mean(axis=0)).tolist()
    result["single_times_max"] = (np.asarray(single) * arr.max(axis=0)).tolist()
    result["mean_six_including_single"] = np.vstack([single, arr]).mean(axis=0).tolist()
    return result


def main(root, out):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Explicit CPU-only environment required")
    spec, result = read(root / "scope.json"), read(root / "results.json")
    old = Path(spec["reference_root"])
    for run in (root, old):
        complete = read(run / "complete.json")
        if (
            complete["status"] != "complete"
            or complete["completed"] != 35
            or file_digest(run / "results.json") != complete["results_sha256"]
        ):
            raise ValueError("Require both complete frozen 35-video experiments")
    if spec["cases"] != read(old / "scope.json")["cases"]:
        raise ValueError("Video/input scope changed")
    frozen = dict(read(root / "prior_predictions.json")["files"])
    for run in (root, old):
        frozen.update(read(run / "prediction_freeze.json")["files"])
        frozen.update(read(run / "results.json")["cost"]["ledger_sha256"])
        for name in (
            "scope.json",
            "results.json",
            "complete.json",
            "preparation.json",
            "svhighlights_eval.py",
        ):
            frozen[str(run / name)] = file_digest(run / name)
        for row in spec["cases"]:
            for name in ("input.json", "tg_contracts.json", "coverage.json"):
                p = run / "inputs" / row["key"] / name
                frozen[str(p)] = file_digest(p)
    prior = read(PRIOR / "analysis.json")
    if file_digest(PRIOR / "analysis.json") != read(PRIOR / "complete.json")["analysis_sha256"]:
        raise ValueError("Prior diagnosis changed")
    frozen[str(PRIOR / "analysis.json")] = file_digest(PRIOR / "analysis.json")
    for path, sha in frozen.items():
        if file_digest(path) != sha:
            raise ValueError("Frozen source changed: " + path)
    # Examples follow the previous four cases plus the largest residual loss/gain;
    # all videos stay in the quantitative denominator.
    pc = result["per_case"]

    def delta(row):
        return pc[row["key"]]["TG5_sport_mean"]["HL-mAP"] - pc[row["key"]]["TG_single"]["HL-mAP"]

    examples = [x["key"] for x in prior["examples"]]
    examples += [min(spec["cases"], key=delta)["key"], max(spec["cases"], key=delta)["key"]]
    examples = list(dict.fromkeys(examples))
    out.mkdir(parents=True, exist_ok=False)
    shutil.copy2(__file__, out / "source_snapshot.py")
    shutil.copy2(Path(__file__).with_name("diagnose_highlightjev_svh_tg.py"), out / "helpers_snapshot.py")
    write_json(
        out / "protocol.json",
        {
            "source_files": frozen,
            "source_run": str(root),
            "old_run": str(old),
            "all35": [r["key"] for r in spec["cases"]],
            "examples": examples,
            "example_selection": "Four previously reviewed cases plus largest residual mean-single loss and gain",
            "example_selection_is_posthoc": True,
            "diagnostics": [
                "Five dimensions alone; full leave-one-out max and mean",
                "Within-video percentile rank max/mean",
                "Outcome/action pair selected by previous diagnosis, not current AP",
                "Fixed product of original single query with max/mean; no thresholds/weight sweep",
                "Equal six-curve mean including single-query anchor",
                "Track previous errors; dimension distribution and native winner shares",
            ],
            "CPU_transforms_are_not_new_model_predictions": True,
            "no_new_sampling_or_prompt_ablation_claimed": True,
            "new_model_calls": 0,
            "new_experiment_tokens": 0,
            "gpu_seconds": 0,
        },
    )
    binding = read(root / "evaluation_binding.json")
    if file_digest(binding["labels_path_for_separate_evaluation"]) != binding["labels_sha256"]:
        raise ValueError("Label binding changed")
    labels = {
        r["vid"]: r["saliency_scores"] for r in read(Path(binding["labels_path_for_separate_evaluation"]))
    }
    ms = importlib.util.spec_from_file_location("svh_eval_frozen", root / "svhighlights_eval.py")
    official = importlib.util.module_from_spec(ms)
    ms.loader.exec_module(official)
    cases, tokens = {}, []
    for row in spec["cases"]:
        key = row["key"]
        record, original_record = (read(r / "inputs" / key / "input.json") for r in (root, old))
        if record != original_record:
            raise ValueError("Visual records differ")
        pred, prev = (read(r / "cases" / key / "prediction.json") for r in (root, old))
        if pred["bounds"] != prev["bounds"]:
            raise ValueError("Native time grid differs")
        contracts, previous = (read(r / "inputs" / key / "tg_contracts.json") for r in (root, old))
        for c, p in zip(contracts, previous[1:], strict=True):
            if (
                c["visual_prefix_sha256"] != p["visual_prefix_sha256"]
                or c["score_mask_sha256"] != p["score_mask_sha256"]
                or row["query_condition"] not in c["question"]["query"]
            ):
                raise ValueError("New treatment not isolated to task text")
            tokens.append(c["input_tokens"] - p["input_tokens"])
        overlap, parts = projection(pred["bounds"], row["duration"], row["n_clips"])
        gt = np.asarray(labels[row["vid"]])
        gt_native = overlap.T @ gt / overlap.sum(axis=0)
        dims, single = pred["dimension_probabilities"], prev["single_probabilities"]
        native = dict(
            zip(
                PRIMARY,
                [
                    single,
                    fuse_max(prev["dimension_probabilities"]),
                    mean_fusion(prev["dimension_probabilities"]),
                    fuse_max(dims),
                    mean_fusion(dims),
                ],
                strict=True,
            )
        )
        native.update(diagnostic_curves(single, dims))
        dense = {a: export(v, parts) for a, v in native.items()}
        stored = read(old / "cases" / key / "dense.json") | read(root / "cases" / key / "dense.json")
        for a in PRIMARY:
            if not np.array_equal(dense[a], [v["score"] for v in stored[a]]):
                raise ValueError("Primary projection not byte-exact")
        ap = {a: 100 * float(official.get_ap(gt, v)) for a, v in dense.items()}
        for a in PRIMARY:
            if abs(round(ap[a], 2) - result["per_case"][key][a]["HL-mAP"]) > 1e-8:
                raise ValueError("Existing AP does not reproduce")
        winner = native_shares(dims)
        stats = {}
        for d in DIMENSIONS:
            p = np.asarray(dims[d])
            stats[d] = {
                "mean_probability": float(p.mean()),
                "positive_mean": float(dense[d][gt == 1].mean()),
                "negative_mean": float(dense[d][gt == 0].mean()),
                "max_winner_share": winner[d],
                "spearman_single": float(spearmanr(p, single).statistic),
                "spearman_old_dimension": float(spearmanr(p, prev["dimension_probabilities"][d]).statistic),
            }
        cells = []
        for i, interval in enumerate(pred["bounds"]):
            cells.append(
                {
                    "index": i,
                    "interval": interval,
                    "GT_positive_fraction": float(gt_native[i]),
                    "dimensions": {d: dims[d][i] for d in DIMENSIONS},
                    "old_dimensions": {d: prev["dimension_probabilities"][d][i] for d in DIMENSIONS},
                    "scores": {a: native[a][i] for a in PRIMARY},
                    "ranks": {a: rank_range(native[a], i) for a in PRIMARY},
                    "dimension_ranks": {d: rank_range(dims[d], i) for d in DIMENSIONS},
                    "max_winners": [d for d in DIMENSIONS if dims[d][i] == native["TG5_sport_max"][i]],
                    "sampled_frame_indices": [
                        j for j, t in enumerate(record["decoded_pts"]) if interval[0] <= t < interval[1]
                    ],
                }
            )
        selected = {
            "single_top": int(np.argmax(single)),
            "new_max_top": int(np.argmax(native["TG5_sport_max"])),
            "new_mean_top": int(np.argmax(native["TG5_sport_mean"])),
        }
        positives = [c for c in cells if c["GT_positive_fraction"] >= 0.25]
        if positives:
            selected["lost_positive"] = max(
                positives, key=lambda c: c["ranks"]["TG5_sport_mean"][0] - c["ranks"]["TG_single"][0]
            )["index"]
        negatives = [
            c for c in cells if c["GT_positive_fraction"] == 0 and c["ranks"]["TG5_sport_mean"][0] <= 20
        ]
        if negatives:
            selected["promoted_unlabeled"] = max(
                negatives, key=lambda c: c["ranks"]["TG_single"][0] - c["ranks"]["TG5_sport_mean"][0]
            )["index"]
        cases[key] = {
            "vid": row["vid"],
            "sport": row["sport"],
            "duration": row["duration"],
            "AP": ap,
            "dimension_stats": stats,
            "native_cells": cells,
            "inspection": selected,
            "positive_sampling_coverage_reused_from_prior": True,
        }
        folder = out / "cases" / key
        folder.mkdir(parents=True)
        write_json(folder / "audit.json", cases[key])
        write_json(
            folder / "offline_curves.json", {a: v.tolist() for a, v in dense.items() if a not in PRIMARY}
        )
        print(key, flush=True)
    rows = list(cases.values())
    mAP = {a: float(np.mean([r["AP"][a] for r in rows])) for a in rows[0]["AP"]}
    for a in PRIMARY:
        if abs(round(mAP[a], 2) - result["groups"]["all35"]["metrics"][a]["HL-mAP"]) > 1e-8:
            raise ValueError("Full35 aggregate mismatch")
    pairs = [
        (a, "TG_single")
        for a in [
            "TG5_sport_max",
            "TG5_sport_mean",
            *DIMENSIONS,
            "outcome_kinetic_mean",
            "outcome_kinetic_max",
            "single_times_mean",
            "single_times_max",
            "mean_six_including_single",
        ]
    ]
    pairs += [("rank_mean", "TG5_sport_mean"), ("rank_max", "TG5_sport_max")]
    contrasts = {
        a + "_minus_" + b: paired_cluster_interval(
            [r["AP"][a] - r["AP"][b] for r in rows], [r["source_video_id"] for r in spec["cases"]]
        )
        for a, b in pairs
    }
    summary = {
        "full35_mAP": mAP,
        "paired": contrasts,
        "dimensions": {
            d: {
                "old_mAP": prior["all_diagnostic_mAP"][d],
                "new_mAP": mAP[d],
                **{
                    f: float(np.mean([r["dimension_stats"][d][f] for r in rows]))
                    for f in rows[0]["dimension_stats"][d]
                },
            }
            for d in DIMENSIONS
        },
        "per_sport_mAP": {
            s: {a: float(np.mean([r["AP"][a] for r in rows if r["sport"] == s])) for a in mAP}
            for s in sorted({r["sport"] for r in rows})
        },
        "prior_sampling_coverage": prior["positive_run_coverage"],
        "input_audit": {
            "same_pixels_and_PTS": 35,
            "same_prefix_and_mask": 175,
            "extra_tokens_range": [min(tokens), max(tokens)],
            "primary_export_error": 0,
        },
        "examples": examples,
        "new_model_calls": 0,
        "gpu_seconds": 0,
    }
    write_json(out / "analysis.json", summary)
    with (out / "per_video.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=["key", "sport", *mAP])
        writer.writeheader()
        writer.writerows({"key": k, "sport": r["sport"], **r["AP"]} for k, r in cases.items())
    for path, sha in frozen.items():
        if file_digest(path) != sha:
            raise ValueError("Source changed during CPU analysis: " + path)
    write_json(
        out / "complete.json",
        {
            "status": "complete",
            "videos": 35,
            "analysis_sha256": file_digest(out / "analysis.json"),
            "old_files_verified_unchanged": len(frozen),
            "new_model_calls": 0,
            "new_experiment_tokens": 0,
            "gpu_seconds": 0,
        },
    )
    print(summary["full35_mAP"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    main(args.root, args.output)
