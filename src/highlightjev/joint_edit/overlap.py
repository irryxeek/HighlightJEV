"""Post-freeze secondary endpoint only. Official two-second overlap is NOT a human edit label."""

import argparse
from pathlib import Path

import numpy as np

from ..campaign import atomic, read
from ..contracts import digest, file_digest
from .protocol import MANIFEST_SHA

TRUTH_SHA = "dea5697c5a736a9c7c2a926528ade204d6c75a56f1b9f8862808a76d763992f3"


def overlap(row, timeline):
    t = row["t"]
    if t % 2 or t < 8 or t + 6 > 2 * len(timeline):
        raise ValueError("Incompatible timeline")
    k = t // 2
    a = 2 * sum(timeline[k - 4 : k + 1])
    b = 2 * sum(timeline[k - 2 : k + 3])

    # Midpoint of both options is the expected random choice; no label-based tie break.
    def choose(name):
        return {"early": a, "late": b, "tie": (a + b) / 2}[row[name]]

    return {
        "early": a,
        "late": b,
        "random": (a + b) / 2,
        "legacy": choose("legacy"),
        "joint": choose("joint"),
    }


def compare(rows, label):
    obs = [overlap(r, label[r["vid"]]) for r in rows]
    groups, ids = np.unique([r["source"] for r in rows], return_inverse=True)
    result = {
        "pairs": len(rows),
        "seconds": 10 * len(rows),
        "pure_overlap_only": True,
        "sum_seconds": {k: sum(r[k] for r in obs) for k in obs[0]},
        "early_more": sum(r["early"] > r["late"] for r in obs),
        "late_more": sum(r["late"] > r["early"] for r in obs),
        "same": sum(r["early"] == r["late"] for r in obs),
    }
    # A tie in overlap supplies no evidence in favour of an edit direction.
    result["more_overlap"] = {
        side: {
            method: sum(
                actual[side] > actual[other] and prediction[method] == side
                for actual, prediction in zip(obs, rows, strict=True)
            )
            for method in ("joint", "legacy")
        }
        for side, other in (("early", "late"), ("late", "early"))
    }
    rng = np.random.default_rng(1216)
    weights = rng.multinomial(len(groups), np.full(len(groups), 1 / len(groups)), size=10000)[:, ids]
    for method in ("early", "late", "random", "legacy"):
        diff = np.array([r["joint"] - r[method] for r in obs])
        samples = (weights @ diff) / weights.sum(1)
        result["joint_minus_" + method] = {
            "mean_seconds_per_pair": float(diff.mean()),
            "descriptive_ci95": np.quantile(samples, [0.025, 0.975]).tolist(),
            "improved": int((diff > 0).sum()),
            "lost": int((diff < 0).sum()),
        }
    return result


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("labels", type=Path)
    args = p.parse_args()
    meta = read(args.out / "e1_model.json")
    rows = read(args.out / "private" / "e1_predictions.json")
    if (
        len(rows) != 142
        or len({r["source"] for r in rows}) != 24
        or meta["manifest"] != MANIFEST_SHA
        or digest(rows) != meta["predictions_sha256"]
    ):
        raise ValueError("Finish and freeze E1 before computing the secondary overlap")
    if file_digest(args.labels) != TRUTH_SHA:
        raise ValueError("Unverified annotation file")
    gt = {x["vid"]: x["saliency_scores"] for x in read(args.labels)}
    if any(set(gt[r["vid"]]) - {0, 1} for r in rows):
        raise ValueError("Expected binary two-second labels")
    report = compare(rows, gt)
    report.update(predictions_sha256=digest(rows), truth_sha256=TRUTH_SHA)
    atomic(args.out / "e1_overlap.json", report)
    print(report)


if __name__ == "__main__":
    run()
