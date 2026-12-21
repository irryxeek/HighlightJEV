"""Build version scores without access to SV labels. Compare exact playback lists."""

import argparse
import statistics as st
from collections import Counter
from copy import deepcopy

import numpy as np

from highlightjev.campaign import atomic, read
from highlightjev.contracts import digest
from highlightjev.joint_edit.e1 import games
from highlightjev.joint_edit.inference import LocalValen
from highlightjev.joint_edit.pipeline import describe
from highlightjev.joint_edit.planner import choices, explain, optimize

from .base import FOLDER, MANIFEST, OLD, RUN
from .probes import check_answers, directory, make_request, record, signature

ARMS = ("original", "wording", "split", "original_all", "original_cut", "split_all", "split_cut")


def save(dest, data):
    dest.parent.mkdir(exist_ok=True, parents=True)
    if dest.exists():
        if digest(read(dest)) != digest(data):
            raise ValueError("Frozen report changed " + str(dest))
    else:
        atomic(dest, data)


def load(g, e, row, key, kind="original", cut=None, restrict=False, mode="shared"):
    req, frames = make_request(row, kind, cut, restrict)
    item = read(directory(g, e) / (key + ".json"))
    if item["signature"] != digest([row["signature"], signature(req, frames), mode]):
        raise ValueError("Wrong input for " + key)
    check_answers(req, item["answers"])
    return item


def plan(events):
    return describe(optimize(choices(events), 30))


def versions(plan):
    return [(c["event"], c["name"]) for c in plan["clips"]]


def one_version(row, answers, k, kind):
    """min is a conjunction score, not a calibrated joint probability."""
    if kind == "split":
        a, b = (answers[k + "_" + name] for name in ("action", "result"))
        action, result = (q["probabilities"]["visible"] for q in [a, b])
        val = min(action, result)
        mode = "unknown" if "unknown" in [a["choice"], b["choice"]] else a["choice"] + "_" + b["choice"]
        row.update(
            action=action,
            result=result,
            mode=mode,
            unknown=max(q["probabilities"]["unknown"] for q in [a, b]),
        )
    else:
        p = answers[k]["probabilities"]
        val = p["complete"]
        row.update(mode=answers[k]["choice"], unknown=p["unknown"])
    row["complete"] = val
    return val


def arms(g, e, row):
    ref = explain(row, g["duration"])
    out = {"original": ref}
    for name in ARMS[1:]:
        r = deepcopy(ref)
        kind, _, scope = name.partition("_")
        if not scope:
            packet = load(g, e, row, name, kind)["answers"]
        for k, v in r["cuts"].items():
            if scope:
                masked = scope == "cut" and v["end"] - v["start"] < len(row["frames"])
                if not masked and kind == "original" and g["split"] == "debug":
                    packet = load(g, e, row, "time_serial", mode="serial")["answers"]
                else:
                    key = f"{kind}_{k}_" + ("cut" if masked else "all")
                    packet = load(g, e, row, key, kind, k, masked)["answers"]
            val = one_version(v, packet, k, kind)
            v["eligible"] = r["retain"] > 0.5 and val >= 0.5
        out[name] = r
    if g["split"] == "eval":
        cpu = LocalValen("cpu").decide(g, e, OLD)
        if cpu["signature"] != row["cached_frames_from"]:
            raise ValueError("Unmatched CPU row")
        out["cpu"] = explain(cpu, g["duration"])
    return out


def pair_stats(events):
    p = [r["cuts"] for r in events if "late" in r["cuts"] and "early" in r["cuts"]]
    direction = Counter()
    valid = Counter()
    modes = Counter()
    for c in p:
        a, b = c["early"], c["late"]
        x, y = a["complete"], b["complete"]
        d = "early" if x > y else "late" if y > x else "tie"
        direction[d] += 1
        flag = "both" if min(x, y) >= 0.5 else "neither" if max(x, y) < 0.5 else d
        valid[flag] += 1
        modes["unknown" if "unknown" in (a["mode"], b["mode"]) else flag] += 1
    return dict(
        n=len(p),
        directions=dict(direction),
        at_half=dict(valid),
        e1_status=dict(modes),
        mean_score={k: st.mean(c[k]["complete"] for c in p) for k in ("short", "early", "late", "full")}
        if p
        else {},
        human_accuracy=None,
    )


def summary(groups):
    result = {}
    for a in next(iter(groups.values())):
        plans = [game[a]["plan"] for game in groups.values()]
        events = [e for game in groups.values() for e in game[a]["events"]]
        result[a] = dict(
            **pair_stats(events),
            matches=len(plans),
            nonempty=sum(p["seconds"] > 0 for p in plans),
            seconds=sum(p["seconds"] for p in plans),
            clips=sum(len(p["clips"]) for p in plans),
            same_as_gpu=sum(
                versions(game[a]["plan"]) == versions(game["original"]["plan"]) for game in groups.values()
            ),
            chosen=Counter(c["name"] for p in plans for c in p["clips"]),
        )
    return result


def replay(split):
    groups = {}
    for g in games(MANIFEST, split):
        cases = [arms(g, e, record(g, e)) for e in g["events"]]
        groups[g["vid"]] = {}
        for a in cases[0]:
            es = [rec[a] for rec in cases]
            groups[g["vid"]][a] = dict(events=es, plan=plan(es))
    save(RUN / (split + "_arms.json"), groups)
    stats = summary(groups)
    save(FOLDER / (split + "_stats.json"), dict(sha256=digest(groups), stats=stats))
    for name, r in stats.items():
        print(name, r["n"], r["directions"], r["at_half"], r["nonempty"], r["clips"], r["seconds"])


def timed():
    modes = ("serial", "batch", "shared")
    records = []
    outputs = {mode: {} for mode in modes}
    for g in games(MANIFEST, "debug"):
        game = g["vid"]
        for e in g["events"]:
            row = record(g, e)
            by = {}
            for m in modes:
                item = load(g, e, row, "time_" + m, mode=m)
                by[m] = item
                judged = explain(dict(row, answers=item["answers"]), g["duration"])
                outputs[m].setdefault(game, []).append(judged)
            records.append(by)
    s = {}
    for m in modes:
        tm = [by[m]["forward_s"] for by in records]
        s[m] = dict(
            n=len(tm),
            seconds=sum(tm),
            p50=st.median(tm),
            p95=float(np.quantile(tm, 0.95)),
            peak_mib=max(by[m]["peak_mib"] for by in records),
            tokens=sum(by[m]["compute_tokens"] for by in records),
        )
    for a, b in [("serial", "batch"), ("serial", "shared"), ("batch", "shared")]:
        results = Counter()
        for by in records:
            for k, x in by[a]["answers"].items():
                y = by[b]["answers"][k]
                results["questions"] += 1
                results["same_answer"] += int(x["choice"] == y["choice"])
                if k != "value":
                    results["boundary_questions"] += 1
                    results["same_gate"] += int(
                        (x["probabilities"]["complete"] >= 0.5) == (y["probabilities"]["complete"] >= 0.5)
                    )
        results["same_edl"] = sum(
            versions(plan(outputs[a][g])) == versions(plan(outputs[b][g])) for g in outputs[a]
        )
        s[a + "_vs_" + b] = dict(factor=s[a]["seconds"] / s[b]["seconds"], **results)
    save(FOLDER / "timing.json", s)
    print(s)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=("debug", "eval", "timed"))
    t = p.parse_args()
    if t.action == "timed":
        timed()
    else:
        replay(t.action)
