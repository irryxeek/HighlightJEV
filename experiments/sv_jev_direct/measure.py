"""Seal executable cut lists before reading the secondary, official overlap endpoint."""

import argparse
from collections import Counter

import numpy as np
from sv_joint_transfer.controls import load_modern, plan_for
from sv_joint_transfer.schedules import validate
from sv_joint_videojev.evaluate import paired
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit import direct
from highlightjev.joint_edit.overlap import TRUTH_SHA

from . import run
from .run import BASE, ROOT, samples


def seal_rows(stage):
    seal = read(BASE / (stage + "_seal.json"))
    rows = read(ROOT / (stage + ".json"))
    games = samples(stage)
    if (
        seal["labels"]
        or seal["output"] != digest(rows)
        or seal["inputs"] != digest(games)
        or seal["run"] != file_digest(run.__file__)
        or seal["code"] != file_digest(direct.__file__)
        or seal["protocol"] != file_digest(BASE / "protocol.md")
    ):
        raise ValueError("Changed protocol or raw results")
    expected = {
        (g["vid"], e["id"], e["core_start"], kind)
        for g in games
        for e in g["events"][:3]
        for kind in (["reverse", "head", "tail"] if stage == "stress" else ["orig"])
    }
    if len(rows) != len(expected) or {(r["vid"], r["event"], r["t"], r["kind"]) for r in rows} != expected:
        raise ValueError("Incomplete joins")
    return games, rows


def stress_report(main, controls, arms):
    by_case = {(r["vid"], r["event"], r["kind"]): r for r in controls}
    matches = []
    for row in main:
        other = [by_case[row["vid"], row["event"], k] for k in ("reverse", "head", "tail")]
        if row["frames"] != other[0]["frames"] or any(row["frames"] == x["frames"] for x in other[1:]):
            raise ValueError("Intervention mismatch")
        matches.append((row, *other))
    report = {}
    for arm in arms:
        offsets = [(direct.SHIFTS[h[arm]], direct.SHIFTS[t[arm]]) for _, _, h, t in matches]
        report[arm] = dict(
            n=len(main),
            base=Counter(x[arm] for x in main),
            reverse=Counter(r[arm] for _, r, _, _ in matches),
            reorder_same=sum(x[arm] == r[arm] for x, r, _, _ in matches),
            avoid_head=sum(h == 4 for h, t in offsets),
            avoid_tail=sum(t == 8 for h, t in offsets),
            both_exact=sum(h == 4 and t == 8 for h, t in offsets),
            moves_correct=sum(t > h for h, t in offsets),
            moves_wrong=sum(t < h for h, t in offsets),
            unchanged=sum(t == h for h, t in offsets),
            seconds_inserted=sum(h - 4 + 8 - t for h, t in offsets),
            fixed_cut_seconds=4 * len(offsets),
        )
    return report


def trace_summary(traces):
    return dict(
        calls=len(traces),
        questions=sum(t["n"] for t in traces),
        **{
            k: sum(t["cost"][k] for t in traces)
            for k in ("preprocess_s", "forward_s", "elapsed_s", "logical_tokens", "visual_tokens")
        },
    )


def prep(stage, games, rows, arms, seal_name):
    by_key = {(r["vid"], r["event"]): r for r in rows}
    if len(by_key) != 3 * len(games) or len(rows) != len(by_key):
        raise ValueError("Unexpected duplicate or missing events")
    entries = {}
    for g in games:
        scores = load_modern(g)
        events = g["events"][:3]
        plans = {
            arm: plan_for(events, scores, arm)
            for arm in ("sum_three", "sum_two", "middle", "early", "center")
        }
        for arm in arms:
            clips = []
            for e in events:
                row = by_key[g["vid"], e["id"]]
                if row["t"] != e["core_start"]:
                    raise ValueError("Core mismatch")
                clips.append(direct.execute(e, row[arm]))
            plans[arm] = dict(seconds=30, clips=sorted(clips, key=lambda x: x["start"]))
        for plan in plans.values():
            validate(g, plan, True)
        entries[g["vid"]] = dict(
            sport=g["sport"], source=g["source_video_id"], end=g["eval_end"], plans=plans
        )
    save(ROOT / (seal_name + "_edl.json"), entries)
    save(
        BASE / (seal_name + "_edl_seal.json"),
        dict(
            labels=False,
            stage=stage,
            code=file_digest(__file__),
            model_answers=digest(rows),
            games=digest(games),
            edls=digest(entries),
        ),
    )


def get_plans(name):
    records = read(ROOT / (name + "_edl.json"))
    proof = read(BASE / (name + "_edl_seal.json"))
    if proof["labels"] or digest(records) != proof["edls"]:
        raise ValueError("Changed decisions")
    return records


def evaluate(name, comparisons):
    records = get_plans(name)
    from svh_montage32_evaluate import TRUTH, runs, score

    if file_digest(TRUTH) != TRUTH_SHA:
        raise ValueError("Official annotations changed")
    labels = {r["vid"]: r["saliency_scores"] for r in read(TRUTH)}
    outcomes = {}
    for v, r in sorted(records.items()):
        if not 2 * (len(labels[v]) - 1) < r["end"] <= 2 * len(labels[v]):
            raise ValueError("Misaligned reference " + v)
        spans = runs(labels[v], r["end"])
        outcomes[v] = {}
        for arm, p in r["plans"].items():
            m = score(p["clips"], spans)
            if m["seconds"] != 30 or m["selected"] != 3:
                raise ValueError("Unequal budgets")
            outcomes[v][arm] = dict(
                **m,
                events={
                    c["event"]: dict(start=c["start"], hit_seconds=score([c], spans)["hit_seconds"])
                    for c in p["clips"]
                },
            )
    result = dict(n=len(records), sha256=digest(outcomes), arms={}, delta={}, edl=digest(records))
    for arm in next(iter(outcomes.values())):
        result["arms"][arm] = {
            k: sum(row[arm][k] for row in outcomes.values())
            for k in ("hit_seconds", "seconds", "complete", "hit", "touched", "segments")
        }
    n = len(records)
    draws = np.random.default_rng(20261216).integers(0, n, size=(10000, n))
    for a, b in comparisons:
        delta = [x[a]["hit_seconds"] - x[b]["hit_seconds"] for x in outcomes.values()]
        changed = [
            (x[a]["events"][e]["hit_seconds"] - x[b]["events"][e]["hit_seconds"])
            for x in outcomes.values()
            for e in x[a]["events"]
            if x[a]["events"][e]["start"] != x[b]["events"][e]["start"]
        ]
        assert sum(delta) == sum(changed)
        result["delta"][a + "-" + b] = dict(
            **paired(delta, draws),
            changed=len(changed),
            improved=sum(d > 0 for d in changed),
            worse=sum(d < 0 for d in changed),
        )
    save(ROOT / (name + "_outcomes.json"), outcomes)
    save(BASE / (name + "_metrics.json"), result)
    return result


def main(stage):
    games, rows = seal_rows(stage)
    if stage == "stress":
        summary = stress_report(seal_rows("pilot")[1], rows, ("single", "structured"))
        save(BASE / "stress_metrics.json", summary)
        print(summary)
        return
    prep(stage, games, rows, ("single", "structured"), stage)
    summary = {
        arm: trace_summary([t for r in rows for t in r["trace"][sl]])
        for arm, sl in (("single", slice(1)), ("structured", slice(1, None)))
    }
    summary["routes"] = Counter(r["reason"] for r in rows)
    save(BASE / (stage + "_cost.json"), summary)
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage")
    p.add_argument("--evaluate", action="store_true")
    a = p.parse_args()
    if a.evaluate:
        print(
            evaluate(
                a.stage, [("structured", "sum_three"), ("single", "sum_three"), ("structured", "single")]
            )
        )
    else:
        main(a.stage)
