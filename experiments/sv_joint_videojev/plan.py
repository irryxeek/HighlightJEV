"""Build all video- and question-driven cuts without reading annotation files."""

import argparse
from collections import Counter

import numpy as np
from sv_joint_transfer.schedules import FIXED, load_plans, validate
from sv_joint_visible.base import OLD, RUN, cached
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.evaluate import decision, direction
from highlightjev.joint_edit.inference import LocalValen
from highlightjev.joint_edit.pipeline import describe
from highlightjev.joint_edit.planner import choices, explain, optimize
from highlightjev.joint_videojev import coverage, questions

from .infer import EXP, PROTOCOL, ROOT, batches, checked_reply, key_for

NEW = ("qa", "joint", "action")
ANCHORS = ("center", "early", "sum_two", "sum_three", "joint_direction", "separate_direction")
assert set(ANCHORS) <= set(FIXED)


def load(stage):
    index = read(ROOT / f"index_{stage}.json")
    seal = read(EXP / f"index_{stage}.json")
    if (
        file_digest(EXP / "protocol.md") != PROTOCOL
        or seal["digest"] != digest(index)
        or seal["model"] != digest(read(EXP / "model.json"))
        or seal["n"] != len(index)
    ):
        raise ValueError("Incorrect input index")
    it = iter(index)
    for g, e, frames, proof in batches(stage):
        orders = ["normal", "swap"] if stage == "eval" and len(frames) == 14 else ["normal"]
        rows = {}
        for order in orders:
            entry = next(it)
            spec = questions(g, e, frames, order=order)
            key = key_for(seal["model"], spec, frames)
            record = read(ROOT / "records" / (key + ".json"))
            if (
                entry
                != dict(
                    vid=g["vid"],
                    event=e["id"],
                    t=e["core_start"],
                    proof=proof,
                    order=order,
                    key=key,
                    signature=record["sha256"],
                )
                or record["spec"] != spec
                or record["key"] != key
            ):
                raise ValueError("Input/answer join mismatch")
            result = checked_reply(record, spec, frames)
            rows[order] = (spec, result)
        yield g, e, rows
    if next(it, None) is not None:
        raise ValueError("Trailing predictions")


def summarize_pair(answers):
    p = {k: x["probabilities"]["complete"] for k, x in answers.items() if k != "value"}
    u = any(answers[k]["choice"] == "unknown" for k in ["early", "late"])
    return dict(
        direction=direction(p["early"], p["late"]),
        short=answers["short"]["choice"],
        status=decision(p["early"], p["late"], u),
        complete=p,
    )


def compare(spec, reply):
    values = coverage(spec, reply["traces"])
    qa = summarize_pair(reply["answers"])
    options = {"qa": qa["complete"]}
    for name in ("joint", "action", "setup", "result"):
        options[name] = {k: x[name] for k, x in values.items()}
    d = {k: direction(v["early"], v["late"]) for k, v in options.items()}
    peaks = {k: int(np.argmax(x)) for k, x in reply["traces"].items()}
    return dict(qa=qa, options=options, directions=d, peaks=peaks)


def performance(costs):
    return {
        k: dict(p50=float(np.median(x)), p95=float(np.quantile(x, 0.95)), total=sum(x))
        for k in ["forward_s", "preprocess_s", "tokens", "total_tokens", "n_questions"]
        for x in [[r[k] for r in costs]]
    }


def diagnostic(rows):
    return dict(
        n=len(rows),
        direction={
            name: dict(Counter(r["directions"][name] for r in rows)) for name in rows[0]["directions"]
        },
        equal_peaks=sum(r["peaks"]["setup"] == r["peaks"]["result"] for r in rows),
        start_first=sum(r["peaks"]["setup"] < r["peaks"]["result"] for r in rows),
        both_accepted=sum(r["qa"]["status"] == "both" for r in rows),
        short=Counter(r["qa"]["short"] for r in rows),
        action_vs_joint=sum(r["directions"]["joint"] != r["directions"]["action"] for r in rows),
    )


def historical(stage):
    pairs, costs, lists = [], [], {}
    for g, e, versions in load(stage):
        v = g["vid"]
        spec, reply = versions["normal"]
        costs.append(reply["cost"])
        valen = read(RUN / cached(g, e))
        record = dict(meta=valen["meta"], answers=reply["answers"])
        group = lists.setdefault(v, {"qa": [], "valen": []})
        for label, row in [("qa", record), ("valen", valen)]:
            group[label].append(explain(row, g["duration"]))
        if not {"early", "late"} <= set(spec["spans"]):
            continue
        item = dict(
            vid=v,
            event=e["id"],
            t=e["core_start"],
            source=g["source_video_id"],
            **compare(spec, reply),
            valen=summarize_pair(valen["answers"]),
        )
        if stage == "eval":
            if not (OLD / cached(g, e)).is_file():
                raise FileNotFoundError("Missing CPU data")
            cpu = LocalValen("cpu").decide(g, e, OLD)
            if cpu["frames"] != valen["frames"]:
                raise ValueError("Different images")
            item.update(cpu=summarize_pair(cpu["answers"]), swap=compare(*versions["swap"]))
            item["directions"]["cpu"] = item["cpu"]["direction"]
        item["directions"]["valen"] = item["valen"]["direction"]
        pairs.append(item)
    plans = {
        v: {k: describe(optimize(choices(events), 30)) for k, events in record.items()}
        for v, record in lists.items()
    }
    merged = dict(pairs=pairs, plans=plans)
    save(ROOT / f"decisions_{stage}.json", merged)
    stats = dict(
        source_records=len(costs),
        timings=performance(costs),
        predictions=digest(merged),
        pairs=diagnostic(pairs),
        labels=False,
        playback={
            name: dict(
                nonempty=sum(bool(x[name]["clips"]) for x in plans.values()),
                seconds=sum(x[name]["seconds"] for x in plans.values()),
                clips=sum(len(x[name]["clips"]) for x in plans.values()),
            )
            for name in ["qa", "valen"]
        },
    )
    if stage == "eval":
        subset = [r for r in pairs if r["cpu"]["short"] == "start"]
        if len(subset) != 26 or sum(r["cpu"]["direction"] == "late" for r in subset) != 18:
            raise ValueError("Historical subgroup drift")
        stats.update(
            original_missing_start=diagnostic(subset),
            same_short_start=diagnostic([r for r in pairs if r["qa"]["short"] == "start"])
            if any(r["qa"]["short"] == "start" for r in pairs)
            else None,
            swapped_changes={
                k: sum(r["directions"][k] != r["swap"]["directions"][k] for r in pairs)
                for k in ["qa", "setup", "result", "joint", "action"]
            },
            max_qa_gap=max(
                abs(row["qa"]["complete"][k] - row["swap"]["qa"]["complete"][k])
                for row in pairs
                for k in row["qa"]["complete"]
            ),
        )
    save(EXP / f"summary_{stage}.json", stats)
    print(stage, stats["pairs"], stats["playback"], flush=True)


def make_plan(rows, name):
    if name not in NEW or len(rows) != 3:
        raise ValueError("Three comparable directions required")
    clips = []
    for r in sorted(rows, key=lambda item: item["t"]):
        side = r["directions"][name]
        if side not in ("early", "late", "tie"):
            raise ValueError("Unknown direction")
        start = r["t"] - (8 if side == "early" else 4)
        clips.append(dict(event=r["event"], start=start, end=start + 10, name=side))
    return dict(seconds=30, clips=clips)


def transfer(stage):
    prior = load_plans()
    all_rows, costs, final = {}, [], {}
    for g, e, versions in load(stage):
        spec, reply = versions["normal"]
        costs.append(reply["cost"])
        item = dict(event=e["id"], t=e["core_start"], **compare(spec, reply))
        all_rows.setdefault(g["vid"], []).append(item)
    for vid, rows in all_rows.items():
        original = prior[vid]["current"]
        g = original["game"]
        if int(stage) != g["group"] or [r["event"] for r in rows] != [e["id"] for e in g["events"][:3]]:
            raise ValueError("Mismatched detector or rank")
        plans = {k: original["plans"][k] for k in ANCHORS}
        plans.update({k: make_plan(rows, k) for k in NEW})
        for p in plans.values():
            validate(g, p, True)
        final[vid] = dict(rows=rows, plans=plans, end=g["eval_end"], sport=g["sport"])
    save(ROOT / f"decisions_{stage}.json", final)
    d = diagnostic([x for rr in all_rows.values() for x in rr])
    save(
        EXP / f"summary_{stage}.json",
        dict(predictions=digest(final), timings=performance(costs), pairs=d, labels=False),
    )
    print(stage, d, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stages", nargs="+", choices=["debug", "eval", "64", "211"])
    for stage in parser.parse_args().stages:
        (historical if stage in ("debug", "eval") else transfer)(stage)
