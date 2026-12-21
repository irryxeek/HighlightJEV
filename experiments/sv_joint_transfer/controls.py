"""Select an executable 10-second interval by 2 s score mass, with no new video calls."""

import gzip
import json
import math

import numpy as np
from sv_joint_visible.fresh import OLD_SHA, cohort
from sv_joint_visible.replay import save
from svh_montage32_prepare import RELEASE

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from .prepare import CURVES, EXP, ROOT, manifest

STEPS = {"center": 4, "middle": 6, "early": 8}
SUPPORT = {"sum_two": ("center", "early"), "sum_three": tuple(STEPS)}
CANDIDATES = ROOT / "mechanical.json"


def choose(scores, t, which):
    if t % 2 or t < 8 or t + 6 > len(scores) * 2:
        raise ValueError("Incomplete fourteen-second comparison")
    sums = {}
    for name, shift in STEPS.items():
        i = (t - shift) // 2
        any_five = scores[i : i + 5]
        assert len(any_five) == 5
        sums[name] = math.fsum(float(x) for x in any_five)
    if not all(math.isfinite(x) for x in sums.values()):
        raise ValueError("Scores must be finite")
    key = max(SUPPORT[which], key=sums.get)
    return key, sums


def plan_for(events, curve, arm):
    clips = []
    for e in events[:3]:
        t = e["core_start"]
        if arm in STEPS:
            mode = arm
        else:
            mode, _ = choose(curve, t, arm)
        a = t - STEPS[mode]
        clips.append(dict(start=a, end=a + 10, event=e["id"], name=mode))
    clips.sort(key=lambda x: x["start"])
    if len(clips) != 3 or any(a["end"] > b["start"] for a, b in zip(clips, clips[1:], strict=False)):
        raise ValueError("A clip is missing or overlaps its neighbor")
    return dict(seconds=30, clips=clips)


def load_old():
    assert file_digest(RELEASE) == OLD_SHA
    with gzip.open(RELEASE) as fp:
        rows = json.load(fp)
    curves = {row["vid"]: row["pred_saliency_scores"] for row in rows}
    assert len(curves) == len(rows) == 318
    return curves


def load_modern(g):
    path = CURVES / "predictions" / (g["vid"] + ".npz")
    if file_digest(path) != g["scout"]["sha256"]:
        raise ValueError("Source score mismatch")
    with np.load(path, allow_pickle=False) as d:
        return d["50A_DC"].astype(float).tolist()


def previous():
    return {g["vid"]: g for group in [False, True] for g in cohort(group)}


def create():
    older = load_old()
    before = previous()
    cases = manifest()
    assert set(before) == {g["vid"] for g in cases}
    table = {}
    for g in cases:
        v = g["vid"]
        rows = before[v]
        assert all(g[k] == rows[k] for k in ("media_sha256", "source_video_id", "eval_end", "sport"))
        curves = {"old": older[v], "current": load_modern(g)}
        assert len(curves["old"]) == len(curves["current"])
        assert all(e["score"] == curves["old"][e["core_start"] // 2] for e in rows["events"])
        table[v] = {}
        for tag, game in [("old", rows), ("current", g)]:
            plans = {k: plan_for(game["events"], curves[tag], k) for k in [*STEPS, *SUPPORT]}
            plans["swap_sum_two"] = plan_for(
                game["events"], curves["old" if tag == "current" else "current"], "sum_two"
            )
            sums = {e["id"]: choose(curves[tag], e["core_start"], "sum_two")[1] for e in game["events"]}
            table[v][tag] = dict(plans=plans, totals=sums)
    meta = dict(games=len(table), sha256=digest(table), manifest=digest(cases), old=OLD_SHA)
    save(CANDIDATES, table)
    save(EXP / "mechanical_seal.json", meta)
    print(meta)


def mechanical():
    rows = read(CANDIDATES)
    meta = read(EXP / "mechanical_seal.json")
    if digest(rows) != meta["sha256"] or meta["manifest"] != digest(manifest()):
        raise ValueError("Unexpected mechanical control")
    return rows


if __name__ == "__main__":
    create()
