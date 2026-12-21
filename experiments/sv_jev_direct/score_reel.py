"""Compare the whole selected reel, allowing different events at the same budget."""

import numpy as np
from sv_joint_videojev.evaluate import paired
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.overlap import TRUTH_SHA

from .measure import get_plans
from .run import BASE, ROOT
from .sanity import recount


def difference(x, y):
    a, b = x["events"], y["events"]
    common = set(a) & set(b)
    added = set(a) - common
    dropped = set(b) - common
    if len(added) != len(dropped):
        raise ValueError("Equal number of events required")
    same = sum(a[k]["hit_seconds"] - b[k]["hit_seconds"] for k in common)
    replaced = sum(a[k]["hit_seconds"] for k in added) - sum(b[k]["hit_seconds"] for k in dropped)
    if x["hit_seconds"] - y["hit_seconds"] != same + replaced:
        raise ValueError("Unaccounted seconds")
    return dict(
        new_events=len(added),
        changed_cuts=sum(a[k]["start"] != b[k]["start"] for k in common),
        shared_delta=same,
        replacement_delta=replaced,
    )


def evaluate(name, comparisons):
    records = get_plans(name)
    from svh_montage32_evaluate import TRUTH, runs, score

    if file_digest(TRUTH) != TRUTH_SHA:
        raise ValueError("Missing references")
    labels = {row["vid"]: row["saliency_scores"] for row in read(TRUTH)}
    results = {}
    for vid, rec in sorted(records.items()):
        truth = labels[vid]
        gt = runs(truth, rec["end"])
        results[vid] = {}
        for k, p in rec["plans"].items():
            row = recount(p["clips"], truth)
            conventional = score(p["clips"], gt)
            if any(row[field] != conventional[field] for field in row if field != "events"):
                raise ValueError("Per-second independent evaluation failed")
            results[vid][k] = row
    n = len(results)
    draws = np.random.default_rng(20261216).integers(0, n, size=(10000, n))
    report = dict(n=n, edl=digest(records), sha256=digest(results), arms={}, delta={})
    for arm in next(iter(results.values())):
        report["arms"][arm] = {
            k: sum(v[arm][k] for v in results.values())
            for k in ("hit_seconds", "complete", "hit", "touched", "seconds", "segments")
        }
    for a, b in comparisons:
        diff = [v[a]["hit_seconds"] - v[b]["hit_seconds"] for v in results.values()]
        reasons = [difference(v[a], v[b]) for v in results.values()]
        report["delta"][a + "-" + b] = dict(
            **paired(diff, draws), **{key: sum(r[key] for r in reasons) for key in reasons[0]}
        )
    save(ROOT / (name + "_outcomes.json"), results)
    save(BASE / (name + "_metrics.json"), report)
    return report
