"""One forward pass decides the three clips and their actual ten-second intervals."""

import argparse
from time import perf_counter

from sv_joint_transfer.controls import choose, load_modern, plan_for
from sv_joint_transfer.schedules import validate
from sv_joint_visible.probes import check_answers
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit import reel

from .measure import get_plans, trace_summary
from .run import BASE, ROOT, Cache, media, samples
from .score_reel import evaluate


def first(cache, state, frames):
    qs = reel.opening(False)
    request = {"state": state, "questions": qs}
    key = digest(
        [
            cache.tag,
            state,
            [f["sha256"] for f in frames],
            [(k, v["instructions"], list(v["criteria"].items())) for k, v in qs.items()],
        ]
    )
    path = ROOT / "raw" / (key + ".json")
    if not path.exists():
        if not cache.measure:
            raise FileNotFoundError(path)
        net = cache.load()
        start = perf_counter()
        answers, cost = net.predict(request, frames)
        cost["elapsed_s"] = perf_counter() - start
        check_answers(request, answers)
        out = dict(questions=qs, request_key=key, cost=cost, answers=answers)
        save(path, dict(output=out, sha256=digest(out)))
    record = read(path)
    result = record["output"]
    if key != result["request_key"] or record["sha256"] != digest(result) or result["questions"] != qs:
        raise ValueError("Raw response drift")
    check_answers(request, result["answers"])
    return result["answers"], dict(key=key, cost=result["cost"], n=len(qs))


def roster(stage):
    if stage == "pilot":
        return samples(stage)
    omit = samples("pilot") if stage == "56" else samples("64")
    group = samples("64" if stage == "56" else "211")
    known = {g["source_video_id"] for g in omit}
    result = [g for g in group if g["source_video_id"] not in known]
    if len(result) != int(stage) or len({g["source_video_id"] for g in result}) != len(result):
        raise ValueError("Sample overlap")
    return result


def execute(g, by_id, answers):
    ranking = answers["next"]["probabilities"]
    ranked = "".join(sorted(reel.IDS, key=lambda i: -ranking[i])[:3])
    pick = answers["slate"]["choice"]
    trims = {i: answers["trim_" + i]["choice"] for i in reel.IDS}
    scores = load_modern(g)
    baseline = plan_for(g["events"], scores, "sum_three")
    fixed = "".join(next(i for i, e in by_id.items() if e == event) for event in g["events"][:3])
    cuts = {
        i: {"early": "lead", "middle": "split", "center": "tail"}[
            choose(scores, e["core_start"], "sum_three")[0]
        ]
        for i, e in by_id.items()
    }
    plans = dict(
        sum_three=baseline,
        slate=reel.play(by_id, pick, trims),
        select_only=reel.play(by_id, pick, cuts),
        trim_only=reel.play(by_id, fixed, trims),
        rank=reel.play(by_id, ranked, trims),
    )
    for p in plans.values():
        validate(g, p, False)
        if p["seconds"] != 30 or len(p["clips"]) != 3 or any(c["end"] - c["start"] != 10 for c in p["clips"]):
            raise ValueError("Time mismatch")
    return plans


def generate(stage, measure):
    if stage == "pilot" and measure:
        raise ValueError("Do not rerun pilot")
    cache = Cache(measure)
    name = "slate_" + stage
    mass = get_plans("mass_" + ("64" if stage == "56" else stage))
    games = roster(stage)
    results = {}
    trace = {}
    if stage == "pilot":
        archived = get_plans("reel_pilot")
        old = read(ROOT / "reel_pilot_trace.json")
        if digest(old) != read(BASE / "reel_pilot_edl_seal.json")["trace"]:
            raise ValueError("Changed original trace")
    for n, g in enumerate(games, 1):
        vid = g["vid"]
        by_id, state, frames = reel.panel(g, {e["id"]: media(g, e) for e in g["events"]})
        ans, receipt = first(cache, state, frames)
        plans = execute(g, by_id, ans)
        if mass[vid]["plans"]["sum_three"] != plans["sum_three"]:
            raise ValueError("Baseline changed")
        if stage == "pilot":
            if receipt != old[vid]["answers"][0]["trace"][0] or any(
                plans[k] != archived[vid]["plans"][k] for k in ("sum_three", "slate", "rank")
            ):
                raise ValueError("Cannot match archived panel")
        plans["mass"] = mass[vid]["plans"]["mass"]
        results[vid] = dict(sport=g["sport"], source=g["source_video_id"], end=g["eval_end"], plans=plans)
        trace[vid] = receipt
        if measure:
            print(n, vid, ans["slate"]["choice"], flush=True)
    save(ROOT / (name + "_trace.json"), trace)
    save(ROOT / (name + "_edl.json"), results)
    seal = dict(
        edls=digest(results),
        trace=digest(trace),
        policy=file_digest(reel.__file__),
        inputs=digest(games),
        code=file_digest(__file__),
        protocol=file_digest(BASE / "slate.md"),
        model=cache.model,
        labels=False,
        cost=trace_summary(list(trace.values())),
    )
    save(BASE / (name + "_edl_seal.json"), seal)
    print(seal["cost"])


def assess(stage):
    name = "slate_" + stage
    seal = read(BASE / (name + "_edl_seal.json"))
    if seal["code"] != file_digest(__file__) or seal["trace"] != digest(read(ROOT / (name + "_trace.json"))):
        raise ValueError("Changed trace")
    r = evaluate(
        name,
        [
            ("slate", "sum_three"),
            ("slate", "mass"),
            ("select_only", "sum_three"),
            ("trim_only", "sum_three"),
            ("slate", "select_only"),
            ("slate", "rank"),
        ],
    )
    print({k: (x["hit_seconds"], x["complete"]) for k, x in r["arms"].items()})
    print(r["delta"]["slate-sum_three"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("stage", choices=("pilot", "56", "211"))
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--evaluate", action="store_true")
    args = cli.parse_args()
    if args.evaluate:
        assess(args.stage)
    else:
        generate(args.stage, args.measure)
