"""Offline QV query-gate diagnosis; consume frozen probabilities, never call a model."""

import argparse
import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import file_digest, write_json
from .decision_types import mean_known
from .full_eval import paired_cluster_interval

ARMS = {
    "original_070": (.70, .70),
    "suff_060_match_070": (.70, .60),
    "suff_050_match_070": (.70, .50),
    "suff_off_match_070": (.70, None),
    "match_off_suff_070": (None, .70),
    "both_060": (.60, .60),
    "both_050": (.50, .50),
    "both_off_value_only": (None, None),
}


def state(p, threshold):
    yes, no = p[0] >= threshold, p[1] >= threshold
    return "yes" if yes and not no else "no" if no and not yes else "unresolved"


def gate(window, match_threshold, suff_threshold):
    """Only change the two query gates; keep every per-dimension decision frozen."""
    value = mean_known([d["fusion_value"] for d in window["dimensions"].values()])
    req = window["request"]
    if suff_threshold is not None:
        if state(req["model_assessed_sufficient"]["probabilities"], suff_threshold) != "yes":
            return None
    if match_threshold is not None:
        match = state(req["match"]["probabilities"], match_threshold)
        if match == "unresolved":
            return None
        if match == "no":
            return 0.0
    return value


def blocker(window):
    m, s = window["request"]["match"]["state"], window["request"]["model_assessed_sufficient"]["state"]
    if s != "yes":
        return "both" if m == "unresolved" else "suff_only"
    return "match_only" if m == "unresolved" else "neither"


def selected_windows(rows, data):
    """Named mechanisms selected from outputs, before this diagnostic opens labels."""
    selections = []
    for key in ("qv_7803", "qv_2321", "qv_8737"):
        ws = data[key]
        fail = [w for w in ws if w["request"]["match"]["state"] == "yes"
                and w["request"]["model_assessed_sufficient"]["state"] != "yes"]
        rules = [("max_sufficiency_control", max(ws, key=lambda w: w["request"]["model_assessed_sufficient"]["probabilities"][0]))]
        if fail:
            rules += [("max_match_among_suff_blocked", max(fail, key=lambda w: w["request"]["match"]["probabilities"][0])),
                      ("nearest_sufficiency_cutoff", max(fail, key=lambda w: w["request"]["model_assessed_sufficient"]["probabilities"][0]))]
        for reason, w in rules:
            selections.append({"key": key, "window_id": w["window_id"], "reason": reason})
    selections += [{"key": "qv_5926", "window_id": "qv_5926:c0015", "reason": "reuse_previous_assistant_negative_visual_audit"},
                   {"key": "qv_5926", "window_id": "qv_5926:c0001", "reason": "max_sufficiency_positive_control"}]
    return selections


def main(root, output):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Explicit CPU-only environment required")
    output.mkdir(parents=True, exist_ok=False)
    spec, result = read(root / "scope.json"), read(root / "results.json")
    if read(root / "complete.json")["results_sha256"] != file_digest(root / "results.json"):
        raise ValueError("Frozen completed result changed")
    rows = [r for r in spec["cases"] if r["dataset"] == "qv"]
    if len(rows) != 20 or sum(len(r["windows"]) for r in rows) != 1488:
        raise ValueError("Refuse to change the complete QV20 denominator")
    paths = [root / p for p in ("scope.json", "results.json", "complete.json", "all_workers_exited.json",
                               "prompt_templates.json", "evaluation_binding.json", "metric_sources.json")]
    paths += list(root.glob("shard_*/requests.jsonl"))
    paths += [root / "source_snapshot/highlightjev" / p for p in ("decision_types.py", "decision_prompts.py")]
    for row in rows:
        paths += [root / "cases" / row["key"] / p for p in ("conditional.json", "dense.json", "complete.json")]
        paths += [root / "inputs" / row["key"] / p for p in ("input.json", "questions.json", "contracts.json")]
    before = {str(p): file_digest(p) for p in paths}
    data = {r["key"]: read(root / "cases" / r["key"] / "conditional.json")["windows"] for r in rows}
    selections = selected_windows(rows, data)
    protocol = {"version": "QV_CONDITIONAL_UNKNOWN_OFFLINE_20261116_V1", "source": str(root),
                "new_model_calls": 0, "new_experiment_tokens": 0, "gpu_allocations": 0, "gpu_seconds": 0,
                "arms": {k: {"match_threshold": m, "suff_threshold": s} for k, (m, s) in ARMS.items()},
                "additional_diagnostic_curves": ["match_probability_only", "suff_probability_only"],
                "denominator": 20, "windows": 1488, "selection": selections,
                "label_access": "Previously viewed development labels; offline sensitivity only, no threshold selection or held-out claim",
                "unchanged": ["all original model outputs", "conditional branch execution", "dimension grades, U, conflicts and No gates", "native evaluator", "unknown export -1"],
                "cannot_infer": ["new model answers", "calibrated confidence", "new prompt efficacy", "causal benefit on unseen data"]}
    write_json(output / "protocol.json", protocol)
    write_json(output / "sources_before.json", before)
    write_json(output / "source_code.json", {str(Path(__file__).resolve()): file_digest(__file__)})
    binding = read(root / "evaluation_binding.json")
    if file_digest(binding["qv_labels"]) != binding["qv_labels_sha256"]:
        raise ValueError("QV labels changed")
    for p, sha in read(root / "metric_sources.json").items():
        if file_digest(p) != sha:
            raise ValueError("Original evaluator source changed")
    sys.path.insert(0, binding["qv_official_source"])
    from standalone_eval import eval as qv
    if Path(qv.__file__).resolve() != Path(binding["qv_official_source"]) / "standalone_eval/eval.py":
        raise ValueError("Wrong evaluator")
    labels = {str(r["qid"]): r for r in map(json.loads, Path(binding["qv_labels"]).read_text().splitlines())}
    records, predictions, per_case, per_case_diag, cases = [], {}, {}, {}, []
    cross, block, probs = Counter(), Counter(), []
    for row in rows:
        key, ws = row["key"], data[row["key"]]
        label = labels[str(row["qid"])]
        if (label["vid"] != row["vid"] or label["query"] != row["query"] or label["duration"] != row["duration"]):
            raise ValueError("QV identity changed")
        truth = qv.mk_gt_scores(label) >= 4
        if truth.shape != (len(ws), 3):
            raise ValueError("Incomplete annotation/score domain")
        curves = {a: [gate(w, *settings) for w in ws] for a, settings in ARMS.items()}
        if curves["original_070"] != [w["fusion"] for w in ws]:
            raise ValueError("Original gate cannot be exactly reproduced")
        curves["match_probability_only"] = [w["request"]["match"]["probabilities"][0] for w in ws]
        curves["suff_probability_only"] = [w["request"]["model_assessed_sufficient"]["probabilities"][0] for w in ws]
        predictions[key], per_case[key] = curves, {}
        for a, v in curves.items():
            scores = np.asarray([-1. if x is None else x for x in v])
            ap = [qv.compute_ap_from_tuple((0, j, truth[:, j], scores))[2] for j in range(3)]
            per_case[key][a] = {"mAP": 100 * float(np.mean(ap)), "Hit1": 100 * float(truth[int(np.argmax(scores))].max()),
                                "unknown_windows": v.count(None), "distinct_scores": len(set(scores))}
        old = result["per_case"][key]["C_conditional_L1"]
        if (abs(per_case[key]["original_070"]["mAP"] - old["VeryGood_mAP"]) > 1e-8
                or per_case[key]["original_070"]["Hit1"] != old["VeryGood_Hit1"]):
            raise ValueError("Original native metrics cannot be reproduced")
        for j, w in enumerate(ws):
            m, s = w["request"]["match"], w["request"]["model_assessed_sufficient"]
            cross[m["state"] + "/" + s["state"]] += 1
            block[blocker(w)] += 1
            probs.append((m["probabilities"][0], s["probabilities"][0]))
            detail = {"key": key, "window_id": w["window_id"], "start": w["bounds"][0], "end": w["bounds"][1],
                      "match_yes": m["probabilities"][0], "suff_yes": s["probabilities"][0],
                      "match_state": m["state"], "suff_state": s["state"], "blocker": blocker(w),
                      "prequery_value": curves["both_off_value_only"][j], "final": w["fusion"],
                      "known_dimensions": len(w["known_dimensions"]), "value_U_dimensions": sum(d["grade"] is not None and d["grade"]["unknown"] for d in w["dimensions"].values()),
                      "relevant_annotation": j in label["relevant_clip_ids"], "VeryGood_votes": int(truth[j].sum()),
                      "target_frames": len(row["windows"][j]["target_decoded_pts_seconds"])}
            records.append(detail)
            if any(x["key"] == key and x["window_id"] == w["window_id"] for x in selections):
                cases.append(detail | {"query": row["query"], "source_video": row["source_video"],
                    "full_dimension_outputs": w["dimensions"],
                    "counterfactual_scores": {a: v[j] for a, v in curves.items()},
                    "annotation_relevant_windows": label["relevant_windows"]})
        own = [v for v in records if v["key"] == key]
        per_case_diag[key] = {"query": row["query"], "source_video": row["source_video"],
            "cross_tab": dict(Counter(x["match_state"] + "/" + x["suff_state"] for x in own)),
            "blockers": dict(Counter(x["blocker"] for x in own)),
            "known_value_hidden": sum(x["final"] is None and x["prequery_value"] is not None for x in own)}
    arms = list(ARMS) + ["match_probability_only", "suff_probability_only"]
    summary = {a: {"mAP": float(np.mean([per_case[r["key"]][a]["mAP"] for r in rows])),
                   "Hit1": float(np.mean([per_case[r["key"]][a]["Hit1"] for r in rows])),
                   "unknown_windows": sum(per_case[r["key"]][a]["unknown_windows"] for r in rows),
                   "paired_mAP_minus_original": paired_cluster_interval(
                       [per_case[r["key"]][a]["mAP"]-per_case[r["key"]]["original_070"]["mAP"] for r in rows],
                       [r["source_video"] for r in rows])} for a in arms}
    categories = {}
    for category in sorted({x["blocker"] for x in records}):
        own = [x for x in records if x["blocker"] == category]
        categories[category] = {"windows": len(own), "relevant_annotation": sum(x["relevant_annotation"] for x in own),
            "verygood_annotator_clip_pairs": sum(x["VeryGood_votes"] for x in own),
            "known_value": sum(x["prequery_value"] is not None for x in own)}
    p = np.asarray(probs)
    output_result = {"cross_tab": dict(cross), "blockers": dict(block), "annotation_breakdown": categories,
        "probability_pearson": float(np.corrcoef(p.T)[0, 1]),
        "probability_quantiles": {k: np.quantile(p[:, i], [0, .1, .25, .5, .75, .9, 1]).tolist() for i, k in enumerate(["match", "suff"])},
        "unresolved_suff_yes_majority": sum(.5 < x[1] < .7 for x in probs),
        "summary": summary, "per_case": per_case, "per_case_diagnostics": per_case_diag,
        "old_controls": result["summary"]["qv"], "reproduced_original_metrics": True,
        "new_model_calls": 0, "new_gpu_seconds": 0, "exploratory_not_new_predictions": True}
    write_json(output / "results.json", output_result)
    write_json(output / "offline_curves.json", predictions)
    write_json(output / "selected_cases.json", cases)
    with (output / "windows.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    after = {str(p): file_digest(p) for p in paths}
    if after != before:
        raise ValueError("Original experimental artifact changed during offline analysis")
    write_json(output / "verification_receipt.json", {"sources_before_equal_after": True,
        "sources_after": after, "new_model_calls": 0, "new_experiment_tokens": 0,
        "new_gpu_allocations": 0, "new_gpu_seconds": 0, "original_attempts": result["attempts"],
        "original_successes": result["successes"], "original_logical_tokens": result["logical_input_tokens"],
        "original_gpu_seconds": result["gpu_seconds"], "environment_cuda_visible_devices": os.environ["CUDA_VISIBLE_DEVICES"],
        "output_sha256": file_digest(output / "results.json")})
    print(json.dumps({"cross_tab": dict(cross), "blockers": dict(block), "pearson": output_result["probability_pearson"],
                      "summary": {a: {k:v for k,v in m.items() if not k.startswith("paired")} for a,m in summary.items()}}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    main(args.root, args.output)
