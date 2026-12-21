"""Only run after all predictions have been sealed. Fixed cuts versus official SV intervals."""

from collections import Counter

import numpy as np
from sv_joint_transfer.prepare import EXP as OLD_EXP
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.overlap import TRUTH_SHA

from .plan import ANCHORS, EXP, NEW, ROOT

NAMES = ANCHORS + NEW
PRIMARY = ("joint", "sum_two")


def sealed(stage):
    summary = read(EXP / f"summary_{stage}.json")
    obj = read(ROOT / f"decisions_{stage}.json")
    if summary["predictions"] != digest(obj) or summary["labels"] is not False:
        raise ValueError("Unsealed or changed predictions")
    return obj


def paired(d, draws):
    values = np.asarray(d, dtype=float)
    sampling = values[draws].mean(axis=1)
    return dict(
        delta=float(values.sum()),
        mean=float(values.mean()),
        ci95=np.quantile(sampling, [0.025, 0.975]).tolist(),
        gained=int(sum(values > 0)),
        lost=int(sum(values < 0)),
        same=int(sum(values == 0)),
    )


def per_match(row, gt):
    from svh_montage32_evaluate import score

    data = {k: score(row["plans"][k]["clips"], gt) for k in NAMES}
    by_id = {k: {c["event"]: c for c in row["plans"][k]["clips"]} for k in NAMES}
    cases = []
    for e in row["rows"]:
        vid = e["event"]
        starts = {k: by_id[k][vid]["start"] for k in NAMES}
        seconds = {k: score([by_id[k][vid]], gt)["hit_seconds"] for k in NAMES}
        for k in NAMES:
            if k != "sum_three" and starts[k] not in (e["t"] - 8, e["t"] - 4):
                raise ValueError("Unexpected direction")
        cases.append(dict(event=vid, core=e["t"], starts=starts, seconds=seconds))
    if any(
        data[k]["seconds"] != 30 or data[k]["hit_seconds"] != sum(c["seconds"][k] for c in cases)
        for k in NAMES
    ):
        raise ValueError("Cut accounting error")
    return dict(cases=cases, scores=data, sport=row["sport"])


def summarize(matches, prior):
    rows = list(matches.values())
    events = [e for row in rows for e in row["cases"]]
    draws = np.random.default_rng(20261216).integers(0, len(rows), size=(10000, len(rows)))

    def contrast(a, b):
        return paired([r["scores"][a]["hit_seconds"] - r["scores"][b]["hit_seconds"] for r in rows], draws)

    scores = {}
    for name in NAMES:
        c = {
            k: sum(r["scores"][name][k] for r in rows)
            for k in ("seconds", "hit_seconds", "hit", "complete", "selected", "touched", "segments")
        }
        if name in ANCHORS and any(c[k] != prior[name][k] for k in c):
            raise ValueError(f"Published result changed for {name}")
        c["overlap_ratio"] = c["hit_seconds"] / c["seconds"]
        c["early"] = sum(e["starts"][name] == e["core"] - 8 for e in events)
        c["vs_sum_two"] = contrast(name, "sum_two")
        c["vs_center"] = contrast(name, "center")
        c["vs_valen"] = contrast(name, "joint_direction")
        c["different"] = sum(e["starts"][name] != e["starts"]["sum_two"] for e in events)
        diff = [e["seconds"][name] - e["seconds"]["sum_two"] for e in events]
        c.update(
            net_won=sum(max(0, x) for x in diff),
            net_lost=sum(max(0, -x) for x in diff),
            event_wins=sum(x > 0 for x in diff),
            event_losses=sum(x < 0 for x in diff),
        )
        if name != "sum_three":
            for target, other in (("early", "center"), ("center", "early")):
                useful = [e for e in events if e["seconds"][target] > e["seconds"][other]]
                c["correct_" + target] = sum(e["starts"][name] == e["starts"][target] for e in useful)
        scores[name] = c
    totals = Counter(
        "early"
        if c["seconds"]["early"] > c["seconds"]["center"]
        else "center"
        if c["seconds"]["early"] < c["seconds"]["center"]
        else "tie"
        for c in events
    )
    oracle = sum(max(e["seconds"]["early"], e["seconds"]["center"]) for e in events)
    return dict(
        n=len(rows),
        orientations=totals,
        upper_bound=oracle,
        scores=scores,
        primary=contrast(*PRIMARY),
        diagnostics={k: contrast("joint", k) for k in ("action", "qa")},
    )


def main():
    samples = {k: sealed(k) for k in ("64", "211")}
    if len(set().union(*samples.values())) != 275 or any(len(v) != int(k) for k, v in samples.items()):
        raise ValueError("Wrong sample identity")
    from svh_montage32_evaluate import TRUTH, runs

    if file_digest(TRUTH) != TRUTH_SHA:
        raise ValueError("Changed annotations")
    labels = {r["vid"]: r["saliency_scores"] for r in read(TRUTH)}
    prior = read(OLD_EXP / "metrics.json")
    report = {}
    for stage, items in samples.items():
        matches = {}
        for vid, row in items.items():
            ys = labels[vid]
            if not 2 * (len(ys) - 1) < row["end"] <= 2 * len(ys) or not any(ys):
                raise ValueError("Mismatched reference time axis")
            matches[vid] = per_match(row, runs(ys, row["end"]))
        save(ROOT / f"overlap_{stage}.json", matches)
        report[stage] = dict(**summarize(matches, prior[stage]["current"]["arms"]), sha256=digest(matches))
        print(stage, report[stage]["orientations"], report[stage]["primary"])
        for k, c in report[stage]["scores"].items():
            print(
                k,
                *[
                    c.get(name)
                    for name in (
                        "hit_seconds",
                        "hit",
                        "early",
                        "correct_early",
                        "correct_center",
                        "event_wins",
                        "event_losses",
                    )
                ],
            )
    save(EXP / "metrics.json", report)


if __name__ == "__main__":
    main()
