"""Three matched sources of evidence for a single-candidate retain/replace decision."""

import argparse
from collections import Counter
from functools import lru_cache

from sv_call_timing.packets import load_game, load_plan, verify_game
from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache, media
from sv_jev_direct.slate import roster
from sv_joint_transfer.controls import STEPS, choose, load_modern
from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit import eligibility as policy
from highlightjev.joint_edit.replace_cut import decide

from . import api
from .common import assess, best, freeze, ordered
from .panels import BASE, IDS, ROOT


@lru_cache(maxsize=1)
def pins():
    return load_plan()["games"]


def broadcast(g):
    vid = g["vid"]
    doc = load_game(vid, pins()[vid]["hash"])
    verify_game(doc)
    if doc["source"] != g["source_video_id"] or doc["labels"] is not False:
        raise ValueError("Wrong recording")
    lines = [r for h in doc["halves"] for r in h["lines"]]
    if not all(r["idx"] == i and r["start"] == 2 * i for i, r in enumerate(lines)):
        raise ValueError("Unaligned onsets")
    return [r["text"] for r in lines]


def prep(g):
    ev = ordered(g)
    curve = load_modern(g)
    lines = broadcast(g)
    result = {}
    for k, e in ev.items():
        cut, _ = choose(curve, e["core_start"], "sum_three")
        start = e["core_start"] - STEPS[cut]
        frames = [f for f in media(g, e) if start <= f["pts"] < start + 10]
        if (
            start % 2
            or len(frames) != 10
            or not all(start + i <= f["pts"] < start + i + 1 for i, f in enumerate(frames))
        ):
            raise ValueError("Frame selection mismatch")
        result[k] = dict(
            frames=frames, core=e["core_start"] - start, start=start, lines=lines[start // 2 : start // 2 + 5]
        )
    return result


def select(g, values):
    labels = sorted(IDS, key=lambda k: ordered(g)[k]["rank"])
    results = {"free": best(g, {k: values[k]["probability"] for k in IDS})}
    for how in ("agree", "edit", "role"):
        indices = decide([values[k][how] for k in labels])
        results[how] = "".join(sorted(labels[idx] for idx in indices))
    return results


def evaluate_game(cache, g):
    clips = prep(g)
    trace = []
    result = {}
    choices = {}
    for arm in ("visual", "text", "shift"):
        per_id = {}
        for i, k in enumerate(IDS):
            c = clips[k]
            lines = None if arm == "visual" else clips[IDS[(i + (3 if arm == "shift" else 0)) % 6]]["lines"]
            state = policy.state(g["sport"], c["frames"], c["core"], lines)
            pair = []
            for rev in (False, True):
                a, t = api.call(cache, state, c["frames"], policy.questions(rev))
                pair.append(a)
                trace.append(t)
            per_id[k] = policy.decide(pair)
        result[arm] = per_id
        local = select(g, per_id)
        if select(g, dict(reversed(list(per_id.items())))) != local:
            raise ValueError("Enumeration order affected selections")
        choices.update({arm + "_" + k: v for k, v in local.items()})
    return choices, dict(values=result, trace=trace, observations=digest(clips))


def run(stage, measure):
    cache = Cache(measure)
    choices = {}
    data = {}
    for g in roster(stage):
        v = g["vid"]
        choices[v], data[v] = evaluate_game(cache, g)
        print(v, cache.added, flush=True)
    name = "evidence_" + stage
    summary = {}
    for arm in ("visual", "text", "shift"):
        vals = [item for record in data.values() for item in record["values"][arm].values()]
        summary[arm] = {k: dict(Counter(it[k] for it in vals)) for k in ("agree", "role", "edit")}
    save(ROOT / f"{name}.json", data)
    cost = trace_summary([t for rec in data.values() for t in rec["trace"]])
    save(BASE / f"{name}_stats.json", dict(summary=summary, cost=cost))
    freeze(
        name,
        stage,
        choices,
        __file__,
        dict(
            data=digest(data),
            model=cache.model,
            request=file_digest(api.__file__),
            policy=file_digest(policy.__file__),
            protocol=file_digest(BASE / "evidence.md"),
        ),
    )
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=("pilot", "56", "211"))
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--evaluate", action="store_true")
    args = p.parse_args()
    if args.evaluate:
        assess(
            "evidence_" + args.stage,
            __file__,
            [("text_agree", "visual_agree"), ("text_agree", "shift_agree")],
        )
    else:
        run(args.stage, args.measure)
