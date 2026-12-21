"""Post-hoc decomposition with frozen review choices. Never use proxy outcomes for editing."""

from collections import Counter
from copy import deepcopy

from svh_montage32_evaluate import compare, runs

from highlightjev.campaign import read
from highlightjev.contracts import digest
from highlightjev.joint_edit.e1 import games

from .base import FOLDER, MANIFEST, RUN, cached
from .objective import measurements, stats, truth_inputs
from .replay import plan, save, versions
from .reviews import frozen_inputs


def merged(row, new, change_value, change_cut):
    combined = deepcopy(new if change_value else row)
    combined["cuts"] = deepcopy((new if change_cut else row)["cuts"])
    if combined["event"] != row["event"] or new["t"] != row["t"] or set(new["cuts"]) != set(row["cuts"]):
        raise ValueError("Cannot pair different events")
    for k, c in combined["cuts"].items():
        if (c["start"], c["end"]) != (row["cuts"][k]["start"], row["cuts"][k]["end"]):
            raise ValueError("Crossed boundaries")
        c["eligible"] = combined["retain"] > 0.5 and c["complete"] >= 0.5
    return combined


def replay():
    archive = frozen_inputs()
    groups = read(RUN / "review_plans.json")
    assert digest(groups) == read(FOLDER / "review_stats.json")["sha256"]
    records = {}
    flags = Counter()
    for g in games(MANIFEST):
        vid = g["vid"]
        controls = groups[vid]
        initial = archive[vid]["original"]["events"]
        pick = controls["arms"]["adaptive"]["pick"]
        dense = controls["dense"]
        for e, r in zip(g["events"], initial, strict=True):
            if r["event"] not in pick:
                continue
            new = dense[r["event"]]
            before, after = [read(RUN / cached(g, e, fps)) for fps in [1, 3]]

            def pts(item):
                return {(f["pts"], f["sha256"]) for f in item["frames"]}

            flags["all_frames"] += len(pts(after))
            flags["new_frames"] += len(pts(after) - pts(before))
            flags["retained_before"] += r["retain"] > 0.5
            flags["retained_after"] += new["retain"] > 0.5
            flags["value_flip"] += (r["retain"] > 0.5) != (new["retain"] > 0.5)
            for name, c in r["cuts"].items():
                flags["versions"] += 1
                a, b = c["complete"] >= 0.5, new["cuts"][name]["complete"] >= 0.5
                flags["gate_on"] += b and not a
                flags["gate_off"] += a and not b
        configs = {
            "initial": (False, False),
            "value": (True, False),
            "boundaries": (False, True),
            "both": (True, True),
        }
        records[vid] = {
            key: plan([merged(e, dense[e["event"]], *c) if e["event"] in pick else e for e in initial])
            for key, c in configs.items()
        }
        assert records[vid]["initial"] == controls["arms"]["none"]["plan"]
        assert records[vid]["both"] == controls["arms"]["adaptive"]["plan"]
    save(RUN / "attribution.json", records)
    ends, labels = truth_inputs()
    rows = []
    changed = Counter()
    for g in games(MANIFEST):
        vid = g["vid"]
        gt = runs(labels[vid], ends[vid])
        for name, selection in records[vid].items():
            changed[name] += versions(selection) != versions(records[vid]["initial"])
            rows.append(dict(vid=vid, arm=name, **measurements(g, selection["clips"], gt, ends[vid])))
    liststats = stats(rows, list(configs))
    paired = {k: compare(rows, "initial", k) for k in configs if k != "initial"}
    result = dict(
        summary=liststats,
        paired=paired,
        changes=changed,
        frame_effects=flags,
        per_game=rows,
        sha256=digest(records),
    )
    save(FOLDER / "attribution.json", result)
    print(changed, flags)
    for vid in records:
        h = [r["hit_seconds"] for r in rows if r["vid"] == vid]
        if min(h) != max(h):
            print(vid, *h)


if __name__ == "__main__":
    replay()
