"""Compare the archived fine-only predictions and their measured review costs."""

import csv
import json
from pathlib import Path

from highlightjev.contracts import file_digest
from highlightjev.full_eval import paired_cluster_interval

ARTIFACTS = Path(__file__).resolve().parents[1] / "docs" / "artifacts"
SCORES = ARTIFACTS / "highlightjev_svh_local_writeback318_2026-12-11" / "per_game.csv"
COSTS = ARTIFACTS / "highlightjev_svh_joint_review318_2026-12-10" / "cost.json"
OUT = ARTIFACTS / "highlightjev_svh_fine_single_split318_2026-12-12"
METHODS = {"single": "JointHigh", "split": "JointHighEqual"}
METRICS = ("HL-mAP", "HL-Hit1", "event_top_hit_pct")


def load_pairs():
    with SCORES.open() as f:
        rows = [r for r in csv.DictReader(f) if r["stage"] == "fine"]
    runs = {(r["vid"], r["panel"]): r for r in rows}
    costs = json.loads(COSTS.read_text())["per_game"]
    if len(runs) != len(rows) or len(rows) != 636 or len(costs) != 318:
        raise ValueError("Expected two unique fine-only predictions per match")
    pairs = []
    for vid in sorted(costs):
        single, split = (runs[vid, panel] for panel in METHODS)
        fixed = ("source", "sport", "development", "seat", "event_id", "target_bins", "event_gt_bins")
        if not all(single[key] == split[key] for key in fixed):
            raise ValueError(f"Different evaluation inputs for {vid}")
        pair = {"vid": vid, **{key: single[key] for key in fixed}}
        for panel, archived in METHODS.items():
            row = runs[vid, panel]
            cost = costs[vid][archived]
            for metric in METRICS:
                pair[f"{panel}_{metric}"] = float(row[metric])
            for key in ("event_top_bin", "top_bin"):
                pair[f"{panel}_{key}"] = int(row[key])
            for key in ("enough", "score"):
                pair[f"{panel}_{key}"] = float(row[key])
            for key in ("input_tokens", "forwards", "forward_seconds"):
                pair[f"{panel}_{key}"] = cost[key]
        for metric in METRICS:
            pair[f"delta_{metric}"] = pair[f"single_{metric}"] - pair[f"split_{metric}"]
        pairs.append(pair)
    return pairs


def summarize(pairs):
    sources = [r["source"] for r in pairs]
    result = {"games": len(pairs), "sources": len(set(sources)), "metrics": {}, "cost": {}}
    for metric in METRICS:
        delta = [r[f"delta_{metric}"] for r in pairs]
        contrast = paired_cluster_interval(delta, sources)
        for panel in METHODS:
            values = [r[f"{panel}_{metric}"] for r in pairs]
            contrast[panel] = sum(values) / len(values)
            if metric != "HL-mAP":
                if any(v not in (0, 100) for v in values):
                    raise ValueError("Unexpected Hit@1 units")
                contrast[f"{panel}_hits"] = values.count(100)
        result["metrics"][metric] = contrast
    for key in ("top_bin", "event_top_bin"):
        result[f"{key}_changed"] = sum(r[f"single_{key}"] != r[f"split_{key}"] for r in pairs)
    for key in ("input_tokens", "forwards", "forward_seconds"):
        result["cost"][key] = {p: sum(r[f"{p}_{key}"] for r in pairs) for p in METHODS}
    return result


def main():
    pairs = load_pairs()
    development = [r for r in pairs if r["development"] == "True"]
    other = [r for r in pairs if r["development"] == "False"]
    if (len(development), len(other)) != (40, 278):
        raise ValueError("Unexpected cohort sizes")
    if {r["source"] for r in development} & {r["source"] for r in other}:
        raise ValueError("Unexpected source shared between cohorts")
    summary = {k: summarize(v) for k, v in [("all318", pairs), ("new278", other), ("pilot40", development)]}
    summary["input_sha256"] = {str(p.relative_to(ARTIFACTS)): file_digest(p) for p in (SCORES, COSTS)}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    with (OUT / "per_game.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(pairs[0]))
        writer.writeheader()
        writer.writerows(pairs)


if __name__ == "__main__":
    main()
