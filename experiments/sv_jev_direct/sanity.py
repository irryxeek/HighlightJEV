"""Independent read-only CPU audit of the direct-edit EDLs at one-second resolution."""

import os
import argparse
import json
import math
from pathlib import Path

import numpy as np

from highlightjev.contracts import digest, file_digest

BASE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/jev_direct_20261219_v1")
OLD = ROOT.parent / "joint_transfer_20261216_v1"
TRANSFER = BASE.parent / "sv_joint_transfer"
CURVES = BASE.parent / "sv_question_coverage"
TRUTH = Path(os.environ.get("JEV_BENCHMARK_ROOT", os.path.expanduser("~/.local/share/highlightjev/benchmark_data")) + "/SVHighlights/annotations/label.json")
STEPS = {"center": 4, "middle": 6, "early": 8}
ACTIONS = {"tail": 4, "split": 6, "lead": 8}
CONTROLS = (*STEPS, "sum_two", "sum_three")
TOTALS = ("hit_seconds", "seconds", "complete", "hit", "touched", "segments")
FULL = ("seam_64", "seam_211", "seam_edge")


def read(path):
    return json.loads(path.read_bytes())


def require(ok, where):
    if not ok:
        raise ValueError(f"Direct edit cross-check failed at {where}")


def cohorts(pilot):
    seal = TRANSFER / "mechanical_seal.json"
    require(file_digest(seal) == "19c85fac5b40a7ed3e32aa9e2e6b18dbd26f916d353b8b88d2857841cc9dd9e0", seal)
    games = read(OLD / "manifest.json")
    old = read(OLD / "mechanical.json")
    require(digest(games) == read(seal)["manifest"] and digest(old) == read(seal)["sha256"], "old plans")
    groups = {s: [g for g in games if str(g["group"]) == s] for s in ("64", "211")}
    if pilot:
        groups["pilot"] = [
            min((g for g in groups["64"] if g["sport"] == s), key=lambda g: g["vid"])
            for s in sorted({g["sport"] for g in groups["64"]})
        ]
    else:
        seal = ROOT / "edge/seal.json"
        require(file_digest(seal) == "881cea5aa16d511df3cd76d407b63e5d91ee82604580aa247efddfc6ae996b26", seal)
        groups["edge"] = read(ROOT / "edge/manifest.json")
        require(digest(groups["edge"]) == read(seal)["manifest"], "edge")
        for key in ("source_video_id", "media_sha256", "vid"):
            require(len({g[key] for g in games + groups["edge"]}) == 285, key)
    return old, groups


def check_decisions(name, groups, old):
    stage = name.removeprefix("seam_")
    games = groups[stage]
    rows = read(ROOT / f"{name}.json")
    natural = [r for r in rows if r["kind"] == "orig"]
    seal = read(BASE / f"{name}_seal.json")
    edl = read(ROOT / f"{name}_edl.json")
    proof = read(BASE / f"{name}_edl_seal.json")
    require(
        proof
        == dict(
            labels=False,
            stage=stage,
            code=file_digest(BASE / "measure.py"),
            model_answers=digest(natural),
            games=digest(games),
            edls=digest(edl),
        ),
        name + " EDL seal",
    )
    model = digest(read(BASE.parent / "sv_joint_specificity/valen.json"))
    expected = dict(labels=False, model=model, inputs=digest(games), output=digest(rows))
    if name == "pilot":
        arms = ("single", "structured")
        expected.update(
            code=file_digest(BASE.parents[1] / "src/highlightjev/joint_edit/direct.py"),
            run=file_digest(BASE / "run.py"),
            protocol=file_digest(BASE / "protocol.md"),
        )
    else:
        arms = ("seam", "force")
        expected.update(version=file_digest(BASE / "seam.py"), spec=file_digest(BASE / "seam.md"))
    require(seal == expected, name + " answer seal")
    index = {(r["vid"], r["event"]): r for r in natural}
    require(len(index) == len(natural) == 3 * len(games), name + " events")
    require(set(edl) == {g["vid"] for g in games}, name + " roster")
    for g in games:
        vid = g["vid"]
        entry = edl[vid]
        require(
            (entry["end"], entry["source"], entry["sport"])
            == (g["eval_end"], g["source_video_id"], g["sport"]),
            vid,
        )
        source = CURVES / "predictions" / f"{vid}.npz"
        require(file_digest(source) == g["scout"]["sha256"], source)
        with np.load(source, allow_pickle=False) as d:
            timeline = d["50A_DC"].astype(float).tolist()
        plans = entry["plans"]
        require(set(plans) == set(CONTROLS + arms), vid + " arms")
        choices = {}
        for e in g["events"][:3]:
            eid, t = e["id"], e["core_start"]
            row = index[vid, eid]
            require(row["t"] == t and 8 <= t <= g["eval_end"] - 6 and t % 2 == 0, vid + "/" + eid)
            sums = {
                k: math.fsum(timeline[(t - s + i) // 2] for i in range(0, 10, 2)) for k, s in STEPS.items()
            }
            choices[eid] = {
                **{k: k for k in STEPS},
                "sum_three": max(STEPS, key=sums.get),
                "sum_two": max(("center", "early"), key=sums.get),
                **{a: row[a] for a in arms},
            }
            if "seam" in arms:
                require(ACTIONS[row["base"]] == STEPS[choices[eid]["sum_three"]], vid + " seam reference")
        anchors = {e["id"]: e["core_start"] for e in g["events"][:3]}
        for arm, plan in plans.items():
            key = f"{name}/{vid}/{arm}"
            if stage != "edge" and arm in CONTROLS:
                require(plan == old[vid]["current"]["plans"][arm], key + " archive")
            clips = plan["clips"]
            require(len(clips) == 3 and {x["event"] for x in clips} == set(anchors), key + " selection")
            previous, duration = 0, 0
            for c in clips:
                eid, a, b = c["event"], c["start"], c["end"]
                cut = choices[eid][arm]
                shift = (STEPS if arm in CONTROLS else ACTIONS)[cut]
                require(
                    type(a) is int
                    and type(b) is int
                    and previous <= a < b <= entry["end"]
                    and b - a == 10
                    and a + shift == anchors[eid]
                    and c["name"] == cut,
                    key + "/" + eid,
                )
                duration += b - a
                previous = b
            require(duration == plan["seconds"] == 30, key + " budget")
    return edl


def recount(clips, labels):
    # All cuts land on whole seconds. Independently count actual played seconds and maximal runs.
    mask = np.zeros(2 * len(labels), dtype=bool)
    events = {}
    for c in clips:
        a, b = c["start"], c["end"]
        mask[a:b] = True
        events[c["event"]] = dict(start=a, hit_seconds=sum(int(labels[s // 2]) for s in range(a, b)))
    require(int(mask.sum()) == 30, "playback union")
    starts = np.flatnonzero(np.diff(np.r_[0, labels, 0]) == 1)
    ends = np.flatnonzero(np.diff(np.r_[0, labels, 0]) == -1)
    parts = [mask[2 * a : 2 * b] for a, b in zip(starts, ends, strict=True)]
    hit = sum(x["hit_seconds"] for x in events.values())
    return dict(
        seconds=30,
        hit_seconds=hit,
        segments=int(np.count_nonzero(np.diff(np.r_[0, mask]) == 1)),
        hit=int(hit > 0),
        touched=sum(int(x.any()) for x in parts),
        complete=sum(int(x.all()) for x in parts),
        events=events,
    )


def check_scores(name, edl, labels, historical):
    metrics = read(BASE / f"{name}_metrics.json")
    scored = read(ROOT / f"{name}_outcomes.json")
    require(
        digest(scored) == metrics["sha256"]
        and metrics["edl"] == digest(edl)
        and set(scored) == set(edl)
        and metrics["n"] == len(edl),
        name + " report",
    )
    first = {}
    for vid, e in sorted(edl.items()):
        y = labels[vid]
        require(set(y) <= {0, 1} and 2 * (len(y) - 1) < e["end"] <= 2 * len(y), vid + " labels")
        require(set(e["plans"]) == set(metrics["arms"]) == set(scored[vid]), vid + " metrics")
        ref = scored[vid]["sum_three"]["events"]
        for arm, p in e["plans"].items():
            key = f"{name}/{vid}/{arm}"
            row = recount(p["clips"], y)
            require(all(scored[vid][arm][k] == v for k, v in row.items()), key)
            if historical and name != "seam_edge" and arm in CONTROLS:
                old = historical[vid]["current"]["scores"][arm]
                require(all(row[k] == old[k] for k in TOTALS), key + " prior scores")
            if arm not in CONTROLS:
                for eid, event in row["events"].items():
                    if event["start"] != ref[eid]["start"]:
                        first.setdefault(arm, (vid, eid, ref[eid]["start"], event["start"]))
    for arm, totals in metrics["arms"].items():
        require(totals == {k: sum(w[arm][k] for w in scored.values()) for k in TOTALS}, name + "/" + arm)
    for pair, stats in metrics["delta"].items():
        a, b = pair.split("-")
        ds = np.array([scored[v][a]["hit_seconds"] - scored[v][b]["hit_seconds"] for v in sorted(scored)])
        dist = np.random.default_rng(20261216).choice(ds, (10000, len(ds))).mean(axis=1)
        diff = [
            x["hit_seconds"] - row[b]["events"][eid]["hit_seconds"]
            for row in scored.values()
            for eid, x in row[a]["events"].items()
            if x["start"] != row[b]["events"][eid]["start"]
        ]
        require(
            stats
            == dict(
                delta=float(ds.sum()),
                mean=float(ds.mean()),
                ci95=np.quantile(dist, [0.025, 0.975]).tolist(),
                gained=int(sum(ds > 0)),
                lost=int(sum(ds < 0)),
                same=int(sum(ds == 0)),
                changed=len(diff),
                improved=sum(x > 0 for x in diff),
                worse=sum(x < 0 for x in diff),
            ),
            name + "/" + pair,
        )
    seconds = {
        k: v["hit_seconds"] for k, v in metrics["arms"].items() if k == "sum_three" or k not in CONTROLS
    }
    print(
        name,
        "games",
        len(edl),
        "EDLs",
        len(edl) * len(metrics["arms"]),
        "overlap_s",
        seconds,
        "first_change",
        first,
    )


def main(pilot):
    names = ("pilot", "seam_pilot") if pilot else FULL
    for name in names:
        for suffix in ("_edl_seal", "_seal"):
            path = BASE / f"{name}{suffix}.json"
            require(path.is_file(), f"missing seal {path.name}; annotations remain unopened")
    old, groups = cohorts(pilot)
    plans = {n: check_decisions(n, groups, old) for n in names}
    # Access to overlap scores and labels only after validating every requested EDL.
    previous = TRANSFER / "metrics_seal.json"
    require(
        file_digest(previous) == "db2d1ab74629ec6e52efc505218ec790791ecf46a1be2e23d4a54a24170c3209", previous
    )
    spec = read(previous)
    require(file_digest(TRUTH) == spec["truth"], "official label seal")
    target = {vid for records in plans.values() for vid in records}
    labels = {r["vid"]: r["saliency_scores"] for r in read(TRUTH) if r["vid"] in target}
    historical = None
    if not pilot:
        historical = read(OLD / "per_match.json")
        require(digest(historical) == spec["matches"], "historical overlap")
    for n, edl in plans.items():
        check_scores(n, edl, labels, historical)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("pilot", "full"))
    main(parser.parse_args().stage == "pilot")
