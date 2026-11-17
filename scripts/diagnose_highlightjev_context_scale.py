"""Posthoc CPU rank-scale check on final AP cells; not a new inference method."""

import argparse
import json
import os
from pathlib import Path

import numpy as np
from scipy.stats import rankdata
from sklearn.metrics import average_precision_score

from highlightjev.campaign import read
from highlightjev.contracts import DIMENSIONS, file_digest, write_json
from highlightjev.query_transfer_analysis import checked_runtime, old_curves, qv_truth


def main(source, analysis):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only diagnostics required")
    old, spec = read(source / "results.json"), read(source / "scope.json")
    before = file_digest(source / "results.json")
    out = analysis / "scale_counterfactual"
    out.mkdir(exist_ok=False)
    write_json(
        out / "protocol.json",
        {
            "fixed_cases": [r["key"] for r in spec["cases"]],
            "intervention": "Per-dimension empirical percentile rank on the final AP grid; average ranks for exact ties; all five dimensions retained",
            "arms": ["equal_percentile", "context_percentile"],
            "weights": "Original frozen importance weights, no fitting or tuning",
            "grid": "QV 2s; Mr.HiSum official float32 5s normalized scores, so original individual AP order/ties are preserved",
            "scope": "AP scale diagnosis only; no new TG, no summary F1 or deployable full-pipeline claim",
            "GT_used_to_fit_normalization": False,
            "not_probability_calibration": True,
            "new_model_calls": 0,
            "gpu_seconds": 0,
        },
    )
    b, qv, helpers, h5py, _ = checked_runtime(source)
    qlabels = {str(r["qid"]): r for r in map(json.loads, Path(b["qv_labels"]).read_text().splitlines())}
    prior = read(Path(spec["reference_root"]) / "results.json")
    details = {}
    with h5py.File(b["mr_labels"], "r") as f:
        for row in spec["cases"]:
            key = row["key"]
            curves = old_curves(source, row)
            if row["dataset"] == "qv":
                scores = {d: curves[d] for d in DIMENSIONS}
                gt = qv_truth(row, qlabels, qv)

                def evaluate(v, gt=gt):
                    return {
                        "VeryGood_mAP": 100
                        * float(
                            np.mean(
                                [
                                    qv.compute_ap_from_tuple((0, j, gt[:, j], np.asarray(v)))[2]
                                    for j in range(3)
                                ]
                            )
                        )
                    }
            else:
                hd = {d: helpers["hd_metrics"](curves[d], f[row["vid"]]["gtscore"][:]) for d in DIMENSIONS}
                scores = {d: hd[d]["official_normalized_scores"] for d in DIMENSIONS}
                gt = hd[DIMENSIONS[0]]["gt_binary"]

                def evaluate(v, gt=gt):
                    # These are already AP-grid diagnostic scores, not 1s model predictions.
                    return {"mAP" + k: 100 * float(average_precision_score(y, v)) for k, y in gt.items()}

            transformed = {d: rankdata(v, method="average") / len(v) for d, v in scores.items()}
            for d in DIMENSIONS:
                measured = evaluate(transformed[d])
                assert all(
                    abs(value - prior["per_case"][key][d][metric]) < 1e-8
                    for metric, value in measured.items()
                )
            w = old["weights"][key]["weights"]
            uniform = np.mean(list(transformed.values()), axis=0)
            weighted = sum(w[d] * transformed[d] for d in DIMENSIONS)
            details[key] = {
                "dataset": row["dataset"],
                "equal_percentile": evaluate(uniform),
                "context_percentile": evaluate(weighted),
            }
    summary = {}
    for ds in ("qv", "mrhisum"):
        rows = [v for v in details.values() if v["dataset"] == ds]
        summary[ds] = {
            arm: {metric: float(np.mean([r[arm][metric] for r in rows])) for metric in rows[0][arm]}
            for arm in ("equal_percentile", "context_percentile")
        }
    assert before == file_digest(source / "results.json") and not helpers["torch"].cuda.is_initialized()
    write_json(
        out / "results.json",
        {
            "summary": summary,
            "per_case": details,
            "all_individual_dimension_APs_preserved": True,
            "new_model_calls": 0,
            "gpu_seconds": 0,
            "source_results_sha256": before,
        },
    )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--analysis", type=Path, required=True)
    a = p.parse_args()
    main(a.source, a.analysis)
