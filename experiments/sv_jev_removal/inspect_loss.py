"""Predeclared deletion test. Input decisions are reconstructed without reading overlaps."""

import os
import argparse
from collections import Counter
from pathlib import Path
from statistics import mean

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_direct.slate import roster
from sv_jev_position import api, common
from sv_jev_position.evidence import broadcast, prep
from sv_jev_position.panels import BASE as PRIOR
from sv_jev_position.panels import ROOT
from sv_jev_position.witness import context
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit import removal as policy
from highlightjev.joint_edit import stakes

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/jev_removal_20261219_v1")


def verify(stage):
    games = roster(stage)
    key = "stakes_" + stage
    sealed = read(PRIOR / f"{key}_seal.json")
    raw = read(ROOT / f"{key}.json")
    if (
        sealed["labels"]
        or digest(games) != sealed["inputs"]
        or digest(raw) != sealed["proof"]["raw"]
        or file_digest(stakes.__file__) != sealed["proof"]["impl"]
    ):
        raise ValueError("Parent decision drift")
    pairs = {}
    for g in games:
        v = g["vid"]
        ranks = {k: e["rank"] for k, e in common.ordered(g).items()}
        initial = common.picked(g)
        new = "".join(sorted(stakes.issue(ranks, raw[v]["aligned"], "promote")))
        if stage == "pilot":
            new = "".join(sorted(k for k, r in ranks.items() if r in (1, 2, 4)))
        pairs[v] = (initial, new)
    if sum(a != b for a, b in pairs.values()) != {"pilot": 8, "56": 19, "211": 46}[stage]:
        raise ValueError("Parent edit count changed")
    return games, pairs, digest(sealed)


def identify(records, stage):
    stats = {}
    if stage == "pilot":
        for i in [0, 1]:
            delta = []
            for rec in records.values():
                for tag in ["old", "new"]:
                    orig, dup = rec[tag][i], rec[tag + "_duplicate"][i]
                    delta.append(
                        (
                            orig["loss"] - dup["loss"],
                            dup["repeat"] - orig["repeat"],
                            orig["own"] - dup["own"],
                            dup["repeated"],
                            orig["repeated"],
                        )
                    )
            stats[str(i)] = dict(
                n=len(delta),
                positive=sum(a > 0 and b > 0 for a, b, *_ in delta),
                loss_drop=mean(r[0] for r in delta),
                repeat_gain=mean(r[1] for r in delta),
                own_drop=mean(r[2] for r in delta),
                identified=sum(r[3] for r in delta),
                natural=sum(r[4] for r in delta),
            )
    return stats


def prereq(stage):
    if stage == "pilot":
        return
    if stage == "56":
        s = read(HERE / "pilot_summary.json")["control"]
        if not all(s[str(i)]["positive"] > 8 for i in [0, 1]):
            raise ValueError("Duplicate test failed")
    if stage == "211":
        z = read(PRIOR / "removal_56_metrics.json")
        a = z["arms"]
        if not 0 < z["changes"]["both-detector"]["moved"] < 19 or any(
            a["both"]["hit_seconds"] <= a[b]["hit_seconds"] or a["both"]["complete"] < a[b]["complete"]
            for b in ["proposed", "detector"]
        ):
            raise ValueError("Failed comparison")


def run(stage, measure, smoke):
    prereq(stage)
    games, pairs, parent = verify(stage)
    cache = Cache(measure)
    records = {}
    plans = {}
    calls = []
    edit = Counter()
    for g in games:
        v = g["vid"]
        old, new = pairs[v]
        if old == new:
            continue
        (x,) = set(old) - set(new)
        (y,) = set(new) - set(old)
        keep = sorted(set(old) & set(new))
        clips = prep(g)
        text = broadcast(g)
        inputs = {k: (c, context(text, c)) for k, c in clips.items()}
        rec = dict(keep=keep, outgoing=x, incoming=y)
        for tag, target in [("old", x), ("new", y)]:
            for duplicate in [False, True] if stage == "pilot" else [False]:
                entries = []
                first = [target, keep[1]] if duplicate else keep
                for order in [first, first[::-1]]:
                    req, pics = policy.presentation(g["sport"], [inputs[k] for k in order], inputs[target])
                    ans, tr = api.call(cache, req, pics, policy.questions())
                    calls.append(tr)
                    entries.append(dict(**policy.votes(ans), key=tr["key"]))
                rec[tag + ("_duplicate" if duplicate else "")] = entries
        records[v] = rec
        result = policy.consent(rec["old"], rec["new"])
        plans[v] = {k: new if b else old for k, b in result.items()}
        edit.update(result)
        print(v, cache.added, flush=True)
        if smoke:
            print("checked", len(calls), "requests", trace_summary(calls))
            return
    for vid, (old, _) in pairs.items():
        if vid not in plans:
            plans[vid] = dict.fromkeys(result, old)
    summary = dict(edits=edit, control=identify(records, stage), cost=trace_summary(calls))
    save(OUT / f"{stage}.json", records)
    save(HERE / f"{stage}_summary.json", summary)
    common.freeze(
        "removal_" + stage,
        stage,
        plans,
        __file__,
        dict(
            protocol=file_digest(HERE / "protocol.md"),
            policy=file_digest(policy.__file__),
            parent=parent,
            model=cache.model,
            raw=digest(records),
            stats=digest(summary),
        ),
    )
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["pilot", "56", "211"])
    m = p.add_mutually_exclusive_group()
    m.add_argument("--measure", action="store_true")
    m.add_argument("--evaluate", action="store_true")
    p.add_argument("--smoke", action="store_true")
    a = p.parse_args()
    if a.evaluate:
        if a.smoke or a.stage == "pilot":
            p.error("no truth used in smoke or pilot")
        common.assess(
            "removal_" + a.stage, __file__, [("both", k) for k in ["proposed", "own", "first", "repeat_only"]]
        )
    else:
        run(a.stage, a.measure, a.smoke)
