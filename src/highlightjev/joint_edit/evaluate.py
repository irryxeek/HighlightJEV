"""E1 descriptive statistics, plus paired analysis only with two complete human rating files."""

import argparse
from collections import Counter
from pathlib import Path

import numpy as np

from ..campaign import atomic, read
from ..contracts import digest, file_digest
from .blind import public_order
from .e1 import pairs
from .inference import LocalValen
from .protocol import MANIFEST_SHA

VALID = {"A", "B", "both", "neither", "unknown"}


def ratings(index, report, rater):
    order = public_order(index, rater)
    if report["rater"] != rater or report["token"] != digest(order)[:12]:
        raise ValueError("Mismatched rater or batch")
    scores = report["answers"]
    if set(scores) != {r["id"] for r in order} or not set(scores.values()) <= VALID:
        raise ValueError("All pairs must have one valid judgment")
    result = {}
    for row, shown in zip(index["pairs"], order, strict=True):
        choice = scores[shown["id"]]
        if choice in ("A", "B"):
            choice = "early" if row["early"]["media"] == shown[choice] else "late"
        result[(row["vid"], row["event"])] = choice
    return result


def direction(early, late):
    return "early" if early > late else "late" if late > early else "tie"


def decision(early, late, unknown):
    if unknown:
        return "unknown"
    if early >= 0.5 and late >= 0.5:
        return "both"
    if early < 0.5 and late < 0.5:
        return "neither"
    return direction(early, late)


def collect(manifest, root, device):
    old = read(manifest.parent / "playlists.json")
    if old["manifest_sha256"] != MANIFEST_SHA or old["labels_read"]:
        raise ValueError("Invalid legacy control")
    eligible, excluded = pairs(manifest)
    historical, rows = {}, []
    engine = LocalValen(device)
    for game, event in eligible:
        vid, eid = game["vid"], event["id"]
        if vid not in historical:
            p = manifest.parent / "m5" / (vid + ".json")
            if file_digest(p) != old["prediction_hashes"][vid]["m5"]:
                raise ValueError("Modified M5 control")
            historical[vid] = {e["id"]: e for e in read(p)["events"]}
        old_event = historical[vid][eid]
        legacy = {t: old_event["answers"][k]["noul"] for k, t in old_event["slot_map"].items()}
        t = event["core_start"]
        old_early, old_late = legacy[f"t{t - 8}"], legacy[f"t{t - 4}"]
        path = root / "decisions" / vid / eid / "fps1.json"
        if not path.is_file():
            raise FileNotFoundError(f"E1 incomplete. Missing {path}")
        record = engine.decide(game, event, root)
        answers = record["answers"]
        scores = {k: answers[k]["probabilities"]["complete"] for k in ("short", "early", "late", "full")}
        early, late = scores["early"], scores["late"]
        unclear = any(answers[k]["choice"] == "unknown" for k in ("early", "late"))
        rows.append(
            {
                "vid": vid,
                "source": game["source_video_id"],
                "sport": game["sport"],
                "event": eid,
                "t": t,
                "early_first": record["order"].index("early") < record["order"].index("late"),
                "joint": direction(early, late),
                "status": decision(early, late, unclear),
                **scores,
                "legacy": direction(old_early, old_late),
                "legacy_early": old_early,
                "legacy_late": old_late,
                "forward_s": record["cost"]["forward_s"],
                "signature": record["signature"],
            }
        )
    return rows, excluded


def counts(rows, field):
    return dict(sorted(Counter(r[field] for r in rows).items()))


def describe(rows):
    by_order = {}
    for flag in (True, False):
        subset = [r for r in rows if r["early_first"] == flag]
        by_order["early_first" if flag else "late_first"] = counts(subset, "joint")
    perf = np.array([r["forward_s"] for r in rows])
    return {
        "n_pairs": len(rows),
        "n_games": len({r["vid"] for r in rows}),
        "n_sources": len({r["source"] for r in rows}),
        "direction": counts(rows, "joint"),
        "legacy": counts(rows, "legacy"),
        "edit_status": counts(rows, "status"),
        "order": by_order,
        "mean_complete": {
            q: float(np.mean([r[q] for r in rows])) for q in ("short", "early", "late", "full")
        },
        "agreement_with_legacy": sum(r["joint"] == r["legacy"] for r in rows),
        "by_sport": {
            s: counts([r for r in rows if r["sport"] == s], "joint")
            for s in sorted({r["sport"] for r in rows})
        },
        "non_monotone_short_pass_both_extensions_fail": sum(
            r["short"] >= 0.5 and max(r["early"], r["late"]) < 0.5 for r in rows
        ),
        "extension_pass_full_fail": sum(max(r["early"], r["late"]) >= 0.5 and r["full"] < 0.5 for r in rows),
        "forward_s": {
            "p50": float(np.median(perf)),
            "p95": float(np.quantile(perf, 0.95)),
            "sum": float(perf.sum()),
        },
    }


def paired(rows, first, second):
    agreed, decisive = [], []
    for r in rows:
        key = r["vid"], r["event"]
        if first[key] != second[key]:
            continue
        row = {**r, "ref": first[key], "always_early": "early", "always_late": "late"}
        agreed.append(row)
        if row["ref"] in ("early", "late"):
            decisive.append(row)
    report = {
        "n": len(rows),
        "disagree": len(rows) - len(agreed),
        "agreement": counts(agreed, "ref"),
        "decisive": len(decisive),
        "direction_accuracy": None,
        "four_way_correct": sum(r["ref"] != "unknown" and r["status"] == r["ref"] for r in agreed),
        "four_way_denominator": sum(r["ref"] != "unknown" for r in agreed),
    }
    if not decisive:
        return report
    keys = ("joint", "legacy", "always_early", "always_late")
    correct = np.array([[r[k] == r["ref"] for k in keys] for r in decisive], dtype=float)
    report["direction_accuracy"] = dict(zip(keys, correct.mean(0).tolist(), strict=True))
    report["predicted_abstentions_on_decisive"] = sum(r["status"] not in ("early", "late") for r in decisive)
    sources, ids = np.unique([r["source"] for r in decisive], return_inverse=True)
    if len(sources) > 1:
        # Resample matches, retaining all comparison pairs within a match.
        weights = np.random.default_rng(1216).multinomial(
            len(sources), np.full(len(sources), 1 / len(sources)), size=10000
        )[:, ids]
        estimates = (weights @ correct) / weights.sum(1, keepdims=True)
        report["joint_minus_control_ci95_pp"] = {
            k: np.quantile(100 * (estimates[:, 0] - estimates[:, i]), [0.025, 0.975]).tolist()
            for i, k in enumerate(keys)
            if i
        }
    return report


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--ratings", type=Path, nargs=2, metavar=("R1", "R2"))
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    rows, excluded = collect(args.manifest, args.out, args.device)
    summary = {
        "protocol": "E1-20261216-v1",
        "manifest": MANIFEST_SHA,
        "excluded": excluded,
        "model": describe(rows),
        "human": None,
        "predictions_sha256": digest(rows),
    }
    directory = args.out / "private"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.ratings:
        idx = read(directory / "index.json")
        if {(r["vid"], r["event"]) for r in idx["pairs"]} != {(r["vid"], r["event"]) for r in rows}:
            raise ValueError("Blinding index and model results disagree")
        a, b = [ratings(idx, read(path), name) for path, name in zip(args.ratings, ("r1", "r2"), strict=True)]
        summary["human"] = paired(rows, a, b)
        summary["response_hashes"] = [file_digest(p) for p in args.ratings]
    atomic(directory / "e1_predictions.json", rows)
    filename = "e1_model.json" if not args.ratings else f"e1_paired_{digest(summary)[:12]}.json"
    atomic(args.out / filename, summary)
    print(args.out / filename)
    print(summary)


if __name__ == "__main__":
    run()
